/** Publication outcome is classified at the HTTP boundary, never from raw errors. */
import type { OverrideFile } from "../../shared/types";
import { decodeOverrides, DirectorError } from "../editor/contracts";

export const UNCERTAIN = "发布结果不确定：停止重试，请由本机管理员核查";
export const UNAVAILABLE = "服务暂不可用，尚未确认保存";
export const CONFLICT = "版本冲突：请重新载入并核对覆盖文件";

export function publicationUncertain(error: unknown): boolean {
  if (!(error instanceof DirectorError)) return true;
  if (error.publication !== null) return error.publication === "uncertain";
  // Legacy injected adapters may use these existing static domain errors.
  return error.code !== UNAVAILABLE && error.code !== CONFLICT;
}

async function body(response: Response, publishing: boolean): Promise<unknown> {
  try {
    return await response.json();
  } catch {
    throw new DirectorError(
      publishing ? UNCERTAIN : "响应内容无法读取",
      publishing ? "uncertain" : null,
    );
  }
}

async function failure(
  response: Response,
  publishing: boolean,
): Promise<never> {
  if (response.status === 409) throw new DirectorError(CONFLICT, "unpublished");
  if (response.status === 503) {
    const value = await body(response, publishing);
    if (
      value &&
      typeof value === "object" &&
      Object.keys(value).length === 1 &&
      "detail" in value &&
      value.detail === "Resource unavailable"
    ) {
      throw new DirectorError(UNAVAILABLE, "unpublished");
    }
    throw new DirectorError(
      publishing ? UNCERTAIN : UNAVAILABLE,
      publishing ? "uncertain" : null,
    );
  }
  if (publishing && !(response.status >= 400 && response.status < 500))
    throw new DirectorError(UNCERTAIN, "uncertain");
  throw new DirectorError(
    `请求未完成（HTTP ${response.status}）`,
    "unpublished",
  );
}

export interface HttpOptions {
  origin: URL;
  token: string;
  fetch: typeof fetch;
}
export function refereeRequest(options: HttpOptions) {
  return async (
    path: string,
    signal: AbortSignal,
    document?: OverrideFile,
  ): Promise<unknown> => {
    const payload = document
      ? JSON.stringify(decodeOverrides(document))
      : undefined;
    let response: Response;
    const fetcher = options.fetch;
    try {
      response = await fetcher(new URL(path, options.origin), {
        method: document ? "PUT" : "GET",
        signal,
        cache: "no-store",
        headers: {
          Authorization: `Bearer ${options.token}`,
          ...(document ? { "Content-Type": "application/json" } : {}),
        },
        ...(document ? { body: payload } : {}),
      });
    } catch {
      throw new DirectorError(
        document ? UNCERTAIN : "请求失败，请检查连接后重试",
        document ? "uncertain" : null,
      );
    }
    if (!response.ok) return failure(response, document !== undefined);
    return body(response, document !== undefined);
  };
}
