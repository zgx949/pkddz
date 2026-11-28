# 本回合完整玩家观测 · 提示词 ${prompt_version}

下面 JSON 的 game_id、turn_id、my_seat 标识当前局、回合和本座位；
my_role 是身份，landlord_seat 是地主座位，teammate_seat 为农民队友或 null。
my_hand 是自己的全部剩余手牌，bottom_cards 是公开底牌，cards_left 是三家剩余张数。
is_my_turn 表示是否轮到本人；must_lead 为 true 时首出不能 PASS。
last_move 是当前需要压制的上一手或 null；history 是本局完整公开动作历史，含所有 PASS。
budget 已由可信调用边界在渲染时更新为实时剩余快照，不是回合开始时的初始预算。
本条消息已给出构造 submit_action 所需的全部观测信息，排序不代表优劣。

```json
${observation_json}
```
