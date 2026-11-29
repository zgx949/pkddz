import { useEffect } from "react";
import { DirectorPage } from "../director/DirectorPage";
import { StagePage } from "../stage/StagePage";
import { ArenaPage } from "../arena/ArenaPage";
import { ShowmatchPage } from "../arena/showmatch/ShowmatchPage";

export function App() {
  const { pathname, search } = window.location;
  useEffect(() => {
    const titles: Record<string, string> = {
      "/": "PKDDZ · AI 斗地主擂台",
      "/stage": "PKDDZ · 播出舞台",
    };
    document.title = titles[pathname] ?? "PKDDZ · 导演工作台";
    if (pathname === "/"
      && new URLSearchParams(search).get("mode") === "happy-call-rob")
      document.title = "PKDDZ · 欢乐叫抢地主";
  }, [pathname, search]);
  if (pathname === "/stage") return <StagePage search={search} />;
  if (pathname === "/") {
    if (new URLSearchParams(search).get("mode") === "happy-call-rob")
      return <ShowmatchPage />;
    return <ArenaPage />;
  }
  if (pathname === "/director") return <DirectorPage />;
  return (
    <main className="not-found">
      <p className="eyebrow">PKDDZ / 404</p>
      <h1>这个页面还不存在</h1>
      <a href="/director">返回导演工作台</a>
    </main>
  );
}
