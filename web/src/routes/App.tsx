import { useEffect } from "react";
import { DirectorPage } from "../director/DirectorPage";
import { StagePage } from "../stage/StagePage";

export function App() {
  const { pathname, search } = window.location;
  useEffect(() => {
    document.title =
      pathname === "/stage" ? "PKDDZ · 播出舞台" : "PKDDZ · 导演工作台";
  }, [pathname]);
  if (pathname === "/stage") return <StagePage search={search} />;
  if (pathname === "/director" || pathname === "/") return <DirectorPage />;
  return (
    <main className="not-found">
      <p className="eyebrow">PKDDZ / 404</p>
      <h1>这个页面还不存在</h1>
      <a href="/director">返回导演工作台</a>
    </main>
  );
}
