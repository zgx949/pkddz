# 默认继续授权与 Q-017 待答登记（item10，2026-11-28）

- 起始 HEAD/main `ce3578d7fc6a9b1f7d20862526b793f94178fa4a` 干净，已合历史保留；本轮仅正常追加分支提交，交付前 rebase 届时最新 main，实际基线见 worker_done。
- 主人 item18 e317/e320、item17 e318/e321、item11 e319/e322 明确默认继续/继续；不是 Claude 亲审新 SHA，历史未答记录保留。
- Q-014 新增队列授权：T-06 原审 `329594dd641f6c61238c2b36667bfaceadccbb27` 独立复核通过后排队；T-11 原审 `ce7228b1ae0e62440a36bdeac7058211f86e4e50` 独立46+50通过，统一导出/复验后排队；实际合入仅待原worker真报告更新。
- Q-016 内部默认：可信owner匹配优先重放、内部duplicate元数据不改原响应；无法无歧义恢复owner才用最小内部store元数据/迁移，跨seat拒NOT_YOUR_TURN，不能泄漏旧move。
- 无缓存新请求 GAME_OVER→STALE_TURN→NOT_YOUR_TURN；暂停无新执行但可可信只读重放；未准入/重复无事件、非法机会处罚或缓存；当前规则parse→在手→classify→PASS/压制。外部DUPLICATE映射留契约适配层，05不改。
- Q-017 依T25 ask `msg_d76ae7cbab5f` 登记overlay字段形状待Claude；RefereeView不可直接作wire，建议不等于新增05字段。
- T-25 思考时序log1p秒归一化及800..3000ms夹值、视觉slowmo/原速音频字幕真实长度后续顺延、set_taunt注入provider重合成仅为协调者内部默认，不冒称Claude裁决，不改audio payload。
- 本轮仅QUESTIONS/此报告；Q-013及Q-015全文保留，02/05/04/06/业务/测试/config/PROGRESS不改；T-06/T-11/T-10/T-25不因登记报完成。
- 最终SHA的四项/diff检查、计数和干净状态随worker_done记录；中央无main租约（T-06先、T-11后），不合main、不push/PR/清理/另启worker。
