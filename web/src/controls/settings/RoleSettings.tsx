/** Both mode drawers share one physical-seat editor and explicit browser saving. */
import { useEffect, useState } from "react";
import type { ShowmatchPersonaId, ShowmatchSeatRole, ShowmatchVoiceProfile } from "../../shared/types";
import type { Players } from "../../arena/session/types";
import { defaultRoles, readPlan, readRoleOptions, roleOptions,
  ROLE_STORAGE_KEY, ROLE_INPUT_HELP, validRoles, type Roles } from "./role-plan";
import "./role-settings.css";

export function useRolePlan(players: Players, change: (players: Players) => void) {
  const [roles, setRoles] = useState<Roles>(() => readPlan()?.roles ?? defaultRoles());
  const [notice, setNotice] = useState("");
  useEffect(() => { const saved = readPlan(); if (saved) change(saved.players); }, []);
  function save() {
    if (!validRoles(roles)) { setNotice(ROLE_INPUT_HELP); return; }
    try {
      window.localStorage.setItem(ROLE_STORAGE_KEY, JSON.stringify({ format: ROLE_STORAGE_KEY,
        players, roles }));
      setNotice("已保存到本机浏览器，刷新后用于下一局。");
    } catch { setNotice("浏览器未允许保存，当前设置仍可用于下一局。"); }
  }
  function restore() {
    const saved = readPlan();
    if (!saved) { setNotice("本机没有有效的已保存方案。"); return; }
    setRoles(saved.roles); change(saved.players); setNotice("已恢复保存方案，仅用于下一局。");
  }
  return { roles, setRoles, save, restore, notice, valid: validRoles(roles) };
}
export type RolePlan = ReturnType<typeof useRolePlan>;
const SEATS = ["物理席 A", "物理席 B", "物理席 C"];
export function RoleSettings({ plan }: { plan: RolePlan }) {
  const [options, setOptions] = useState<typeof roleOptions | null>(null);
  useEffect(() => {
    const abort = new AbortController();
    void readRoleOptions(abort.signal).then((value) => setOptions(value as typeof roleOptions))
      .catch(() => {}); // Bundled, mechanically generated capabilities remain usable offline.
    return () => abort.abort();
  }, []);
  // Native maxlength counts UTF-16 units; validRoles enforces Unicode code points.
  const catalog = options ?? roleOptions;
  function update(index: number, patch: Partial<ShowmatchSeatRole>) {
    const next = structuredClone(plan.roles); next[index] = { ...next[index]!, ...patch };
    plan.setRoles(next);
  }
  return <section className="role-settings" aria-label="三席角色设置">
    <h3>名字、人设与音色</h3>
    <p>绑定物理席 A / B / C，换地主与切换视角均不换人。编辑仅用于下一局，不追改当前局。</p>
    {plan.roles.map((role, index) => <fieldset key={index}>
      <legend>{SEATS[index]}</legend>
      <label>显示昵称<input aria-label={`${SEATS[index]}昵称`} value={role.display_name}
        maxLength={catalog.max_name_length * 2} onChange={(event) => update(index,
          { display_name: event.target.value })} /></label>
      <label>人设<select aria-label={`${SEATS[index]}人设`} value={role.persona_id}
        onChange={(event) => update(index, { persona_id: event.target.value as ShowmatchPersonaId,
          custom_style: "" })}>
        {catalog.presets.map((preset) => <option key={preset.id} value={preset.id}>{preset.label}</option>)}
        <option value="custom">自定义短人设</option>
      </select></label>
      {role.persona_id === "custom" && <label>演出风格<textarea
        aria-label={`${SEATS[index]}自定义人设`} maxLength={catalog.max_style_length * 2}
        placeholder="例如：温柔幽默的武侠掌柜，说话简短"
        value={role.custom_style ?? ""} onChange={(event) => update(index,
          { custom_style: event.target.value })} /></label>}
      <label>音色<select aria-label={`${SEATS[index]}音色`} value={role.voice_profile}
        onChange={(event) => update(index, { voice_profile: event.target.value as ShowmatchVoiceProfile })}>
        {catalog.voices.map((voice) => <option key={voice.id} value={voice.id}>{voice.label}</option>)}
      </select></label>
    </fieldset>)}
    <small>自定义与中性 Bot 使用固定友善台词，不会理解或生成自由人设。音色选择不会自动试音。</small>
    {!plan.valid && <p role="alert">{ROLE_INPUT_HELP}</p>}
    <div className="role-plan-buttons">
      <button type="button" disabled={!plan.valid} onClick={plan.save}>保存本机方案</button>
      <button type="button" onClick={plan.restore}>恢复已保存方案</button>
      <button type="button" onClick={() => plan.setRoles(defaultRoles())}>恢复默认角色</button>
    </div>
    <p role="status">{plan.notice}</p>
  </section>;
}
