/** Six frozen OverrideFile edits, plus explicit full-file import/export. */
import { useState } from "react";
import type { CameraPreset, OverrideEdit } from "../../shared/types";
import type { DirectorController, DirectorSnapshot } from "../session/controller";
import { eventLabel } from "../preview/ReplayPreview";
import { RecoveryFiles } from "./RecoveryFiles";

const names: Record<OverrideEdit["op"], string> = {
  set_camera: "镜头",
  set_taunt: "台词",
  set_think_ms: "思考时长",
  slowmo: "慢放",
  insert_pause: "留白",
  add_marker: "精彩标记",
};
export function EditPanel({
  controller,
  state,
  selectedEvent,
  selectEvent,
}: {
  controller: DirectorController;
  state: DirectorSnapshot;
  selectedEvent: number;
  selectEvent(seq: number): void;
}) {
  const [op, setOp] = useState<OverrideEdit["op"]>("set_camera");
  const [preset, setPreset] = useState<CameraPreset>("top");
  const [text, setText] = useState("");
  const [duration, setDuration] = useState(1500);
  const [rate, setRate] = useState(0.5);
  const [after, setAfter] = useState(true);
  const [file, setFile] = useState("");
  const [fileError, setFileError] = useState("");
  const add = () => {
    const event_seq = selectedEvent;
    const edits: Record<OverrideEdit["op"], OverrideEdit> = {
      set_camera: { op: "set_camera", event_seq, preset },
      set_taunt: { op: "set_taunt", event_seq, text },
      set_think_ms: { op: "set_think_ms", event_seq, duration_ms: duration },
      slowmo: { op: "slowmo", event_seq, rate },
      insert_pause: {
        op: "insert_pause",
        event_seq,
        after,
        duration_ms: duration,
      },
      add_marker: { op: "add_marker", event_seq, label: text },
    };
    controller.add(edits[op]);
  };
  const exportFile = () => {
    if (!state.documentKnown) return;
    const document = state.dirty
      ? state.draft
      : (state.savedFile ?? state.draft);
    if (!document) return;
    const blob = new Blob([JSON.stringify(document, null, 2)], {
      type: "application/json",
    });
    const url = URL.createObjectURL(blob);
    const anchor = window.document.createElement("a");
    anchor.href = url;
    anchor.download = `${state.game}.overrides.json`;
    anchor.click();
    URL.revokeObjectURL(url);
  };
  return (
    <section className="panel editor-panel" aria-labelledby="edit-heading">
      <div className="panel-heading">
        <h2 id="edit-heading">演出编辑</h2>
        <span>
          {state.dirty ? "未保存草稿" : "覆盖文件"} · base rev{" "}
          {state.draft?.base_rev ?? "—"}
        </span>
      </div>
      <div className="editor-content">
        {state.publicationBarrier && (
          <div className="notice-banner" role="status">
            发布结果待核查，当前只读。
            {state.publicationBarrier.confirmedRev !== null
              ? `已收到发布 rev ${state.publicationBarrier.confirmedRev} 回执；需重新载入匹配版本及事实后核对，当前只读。`
              : "原 PUT 终态未知，当前只读。GET、切局、重连或导入均不能证明请求已结束；请由本机管理员人工核查，本页不提供盲目重试。"}
            <details>
              <summary>查看原请求完整草稿（供核查，非当前已发布文件）</summary>
              <pre>{JSON.stringify(state.publicationBarrier.document, null, 2)}</pre>
            </details>
          </div>
        )}
        {!state.documentKnown && !state.publicationBarrier && state.timeline && (
          <div className="notice-banner">
            <p>
              当前 rev
              已有覆盖。请导入完整覆盖文件以保留已有编辑，或明确从空文件替换。
            </p>
            <button
              onClick={() => controller.replaceEmpty()}
              disabled={state.saving || !!state.publicationBarrier}
            >
              以空覆盖开始完整替换
            </button>
          </div>
        )}
        {state.recoveryFile && !state.publication && (
          <button onClick={() => controller.restoreRecovery()}>
            将保留草稿显式载入为完整替换
          </button>
        )}
        <RecoveryFiles controller={controller} state={state} />
        <fieldset disabled={!state.editable || state.saving}>
          <legend>编辑草稿 · 保存后重编译</legend>
          <label>
            目标事件
            <select
              value={selectedEvent}
              onChange={(event) => selectEvent(Number(event.target.value))}
            >
              {!state.events.length && <option value="0">等待事件</option>}
              {state.events.map((event) => (
                <option key={event.seq} value={event.seq}>
                  #{event.seq} {eventLabel(event)}
                </option>
              ))}
            </select>
          </label>
          <label>
            编辑类型
            <select
              value={op}
              onChange={(event) =>
                setOp(event.target.value as OverrideEdit["op"])
              }
            >
              {Object.entries(names).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </label>
          {op === "set_camera" && (
            <label>
              镜头预设
              <select
                value={preset}
                onChange={(event) =>
                  setPreset(event.target.value as CameraPreset)
                }
              >
                {["wide", "top", "closeup_0", "closeup_1", "closeup_2"].map(
                  (value) => (
                    <option key={value}>{value}</option>
                  ),
                )}
              </select>
            </label>
          )}
          {(op === "set_taunt" || op === "add_marker") && (
            <label>
              {op === "set_taunt" ? "演出台词" : "标记文字"}
              <input
                value={text}
                onChange={(event) => setText(event.target.value)}
              />
            </label>
          )}
          {(op === "set_think_ms" || op === "insert_pause") && (
            <label>
              时长毫秒
              <input
                type="number"
                min="0"
                step="1"
                value={duration}
                onChange={(event) => setDuration(Number(event.target.value))}
              />
            </label>
          )}
          {op === "slowmo" && (
            <label>
              慢放系数
              <input
                type="number"
                min="0.01"
                max="1"
                step="0.01"
                value={rate}
                onChange={(event) => setRate(Number(event.target.value))}
              />
            </label>
          )}
          {op === "insert_pause" && (
            <label>
              留白位置
              <select
                value={after ? "after" : "before"}
                onChange={(event) => setAfter(event.target.value === "after")}
              >
                <option value="after">事件后</option>
                <option value="before">事件前</option>
              </select>
            </label>
          )}
          <button onClick={add}>加入编辑</button>
          <button
            onClick={() =>
              controller.add({
                op: "add_marker",
                event_seq: selectedEvent,
                label: "精彩瞬间",
              })
            }
          >
            ★ 标记此事件
          </button>
        </fieldset>
        <ol className="draft-list">
          {state.draft?.edits.map((edit, index) => (
            <li key={index}>
              <span>
                #{edit.event_seq} · {names[edit.op]}{" "}
                <code>{JSON.stringify(edit)}</code>
              </span>
              <button
                aria-label={`删除编辑 ${index + 1}`}
                disabled={state.saving || !state.editable || !!state.publicationBarrier}
                onClick={() => controller.remove(index)}
              >
                删除
              </button>
            </li>
          ))}
        </ol>
        <div className="editor-actions">
          <button
            className="primary"
            disabled={
              !state.dirty ||
              !state.editable ||
              !state.documentKnown ||
              !!state.publication ||
              state.saving ||
              state.busy
            }
            onClick={() => void controller.save()}
          >
            {state.saving ? "正在保存并核对…" : "保存覆盖并重新载入"}
          </button>
          <button
            disabled={!state.draft || !state.documentKnown}
            onClick={exportFile}
          >
            {state.savedFile && !state.dirty
              ? "导出已保存覆盖"
              : "导出覆盖文件"}
          </button>
        </div>
        <details>
          <summary>载入 / 查看完整覆盖文件</summary>
          <p className="muted">
            保存是完整替换。仅导入本局冻结格式 JSON；凭证不进入文件。
          </p>
          <label>
            选择覆盖文件
            <input
              type="file"
              accept="application/json,.json"
              disabled={!state.timeline || state.saving || !!state.publication}
              onChange={(event) => {
                const chosen = event.target.files?.[0];
                if (chosen)
                  void chosen
                    .text()
                    .then((text) => {
                      setFile(text);
                      setFileError("");
                    })
                    .catch(() => setFileError("文件读取失败"));
              }}
            />
          </label>
          <label>
            覆盖文件 JSON
            <textarea
              rows={5}
              value={file}
              onChange={(event) => setFile(event.target.value)}
              placeholder={'{"base_rev":1,"edits":[]}'}
            />
          </label>
          {fileError && <p role="alert">{fileError}</p>}
          <button
            disabled={
              !state.timeline || state.saving || !!state.publication || !file
            }
            onClick={() => controller.importFile(file)}
          >
            载入覆盖文件草稿
          </button>
          <button
            disabled={!state.draft || !state.documentKnown}
            onClick={() =>
              setFile(
                JSON.stringify(
                  state.dirty ? state.draft : (state.savedFile ?? state.draft),
                  null,
                  2,
                ),
              )
            }
          >
            查看当前覆盖 JSON
          </button>
        </details>
        <p className="muted">
          只发送 OverrideFile。原始 events 不可编辑；503
          或版本冲突不会显示保存成功。
        </p>
      </div>
    </section>
  );
}
