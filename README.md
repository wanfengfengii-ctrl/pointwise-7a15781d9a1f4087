# 河汀社区电台双路返听排练服务

值班员开场，领读员和提示员为指定拍位交原声，音响员分配并发行主备件。返听席逐件点收，可以断开发行端并练习本席静音。班长关场后按实际返听顺序复核声音和出处。

需要 Python 3.11 和随 Python 提供的 SQLite。服务只监听 `127.0.0.1`，使用两个独立的数据库文件 `publisher.sqlite3`、`seat.sqlite3`。

```sh
python3 -B -m session.http init --state ./radio-state --sample
python3 -B -m session.http serve --state ./radio-state --port 8080
python3 -B -m examples.demo
python3 -B check_project.py
```

控制台物化项目时提供 `check_project.py`。独立检出也可运行 `python3 -B -m unittest discover -v`。演示在临时目录使用真实环回 HTTP，点收备路后移开发行库，离线完成返听、迟到件点收和收场。它核对实际结果后输出场景 JSON。`init` 只建缺失表。`--sample` 还会补兼容样例中缺失的配置、原声或覆盖，保留已登记输入、已编辑覆盖、原执和班报。演练结束后可以将移开的发行库放回原路径，再以在线模式启动。`serve --port 0` 由系统分配端口，进程启动时输出含实际 `port` 的一行 JSON。

## 一拍排练流程

1. 值班员调用 `/open`，为场次登记席位、说话人和每拍块长。
2. J 与 K 调用 `/register`，各自提交本拍整数采样及任次号。
3. 音响员调用 `/assign`，以任次号登记主路和备路的实际覆盖。
4. 音响员调用 `/issue`。发行端在一次事务内核对覆盖、冻结本拍并保存主备件和发行号。
5. 值班员将实际送达的单件提交 `/receive`。每份件都可以独立点收。已拿到的路件在发行端下线后仍可点收。
6. 值班员调用 `/listen`，指定本席静音集合。受理成功时，实际音频与逐任次出处一起签执。
7. 值班员调用 `/receipt` 按原号复核。迟到件供后续新号使用。
8. 班长调用 `/seal` 关闭新返听并签班报，再通过 `/report` 复领固定实播记录。

## 环回 HTTP

POST 使用 JSON 对象及 `Content-Type: application/json`，GET 使用 URL 查询参数。下表列出全部参数。标识为非空、无首尾空白的可打印字符串。席位编号在本席端库内唯一。任次号以场拍为范围，返听原号以席位为范围，发行号和班报号各自在所属库内唯一。

| 方法与路径 | 参数 | 成功响应 |
| --- | --- | --- |
| POST `/open` | `round_id`, `seats` 字符串数组, `speakers` 字符串数组, `beats` 拍位到正整数块长的对象 | 开场配置和 `status` |
| GET `/round` | `round_id` | 当前场次配置 |
| POST `/register` | `round_id`, `beat`, `utterance`, `speaker`, `samples` 整数数组 | 固定原声登记 |
| GET `/utterance` | `round_id`, `beat`, `utterance` | 固定原声登记 |
| POST `/assign` | `round_id`, `beat`, `route` 为 `main` 或 `backup`, `utterances` 任次号数组 | 本路实际覆盖 |
| GET `/assignments` | `round_id`, `beat` | 各已登记路别的任次号数组 |
| POST `/issue` | `round_id`, `beat`, `issue_id` | `round_id`, `beat`, `issue_id`, `packets` |
| GET `/issue` | `issue_id` | 原发行结果 |
| GET `/packet` | `packet_id` | 固定路件 |
| GET `/packets` | `round_id`, `beat` | 已发行固定路件数组，主路在前 |
| POST `/receive` | `seat`, `packet` 为发行响应中的一个完整路件 | `status: received` 及席位、拍位、路别和路件号 |
| POST `/listen` | `seat`, `beat`, `request_id`, `mute` 说话人数组 | `status: played` 的固定原执，或 `status: waiting` |
| GET `/receipt` | `seat`, `request_id` | 该席固定原执 |
| POST `/retakes` | `retake_id`, `round_id`, `seat`, `beat`, `issue_id`, `original`, `replacement` | `status: issued`、统一 `policy` 和固定改读件 `packet` |
| POST `/retakes/reserve` | 同 `/retakes` 申请字段（仅 reserve 口径） | `status: reserved` 的保留回执 |
| POST `/retakes/accept` | `seat`, `packet` 为完整改读件 | `status: applied`，或旧读已首听时 409 `status: rejected` |
| GET `/retakes` | `seat`, `retake_id` | 席端已知的 `retake_id`、`policy`、`status` |
| GET `/retake-packet` | `retake_id` | 发行端固定件 `packet`、`policy` 与当前办理状态 |
| POST `/seal` | `round_id`, `report_id` | `status: sealed` 的固定班报 |
| GET `/report` | `report_id` | 固定班报 |

完整输入见 `examples/rehearsal.json`。席位、说话人和拍位配置均须非空，名册不接受重复条目。每路覆盖须非空，重复任次号按集合归并。发行需要两路覆盖齐备。同一场拍只发行一组固定路件。原发行号同场同拍复领，不能改绑。原声同任次同内容可复交。冻结后不得新增该拍原声或修改覆盖。

V1 路件记录 `version`, `packet_id`, `issue_id`, `round_id`, `beat`, `route`, `length`, `utterances`。每条原声带任次、说话人和整数采样。路件号由除自身外的正文确定，供席端检查固定内容，此约定用于本地演练的来件内容核对。并存副本须同发行，每个重叠任次的说话人与采样须一致。同一件可重复点收。

每个采样位置对入选任次求整数和，最后将和截幅至 −10 到 10。任次重复须按身份合并，采样相等的不同任次仍各计一次。仅两路实际均收到同一任次时才优先采用主路。`origins` 按任次排序，逐条保存 `utterance`, `speaker`, `route`。有件但静音后无入选任次时，提交等长零块和空出处。无件时返回 `waiting`，原号仍可续办。原执含本场、本席、拍位、原号、规范静音集合、`samples`, `origins` 和实际提交 `sequence`。静音集合顺序及重复项不影响同参复领。班报的 `playback` 依提交序保存各笔的 `sequence`, `seat`, `beat`, `request_id`, `samples`, `origins`；有正式原执才可收场。已签报告和关闭状态同事务提交。

## 定席改读

一场的一个指定席拍只办一次改读，业务细则见 `RETAKES.md`。补录必须是同拍同说话人、预登但未编入该发行任一路的另一条原声；旧任次须属于该发行的任一路。全服务公布唯一口径 `policy`，取值 `reserve` 或 `on_arrival`，由 `init --policy` 写入席端配置，缺省为 `on_arrival`。改读件为 V2 固定对象，绑定改读号、场、席、拍、原发行、两任次、说话人和补录样值，件号沿用除自身外正文的哈希约定。

`POST /retakes` 在发行端冻结固定件并回执，同时在席端登记一条待裁决记录；同号同参复领原回执。reserve 口径可先 `POST /retakes/reserve` 停用旧读，装妥前会用旧读的 `/listen` 返回 HTTP 202 `status: pending` 且不签正式首执，到件后以原请求号续办；不涉及旧读的返听与无件 `waiting` 不受影响。on_arrival 口径装妥前照常返听，一旦正式首执的 `origins` 实际用过旧读，`POST /retakes/accept` 即以 HTTP 409 判 `rejected`，原读保持可用。装妥（`applied`）后，仅当次实收、静音和原去重口径选中旧任次时才替换为补录样值，首执与班报对应条目附 `retake` 对象，其中 `packet_id` 指向当次选中旧任次的原实收路件；旧任次未入选时照常出声且不附改读出处，迟到原路件同样执行改读。

席端凭同发行任一路件的实收依据即可断源裁决，发行端离线时出件和 `/retake-packet` 复领返回 503，席端各 GET 与装妥不依赖发行库。`GET /retakes` 只查席端结果（`reserved`、`applied`、`rejected`，无结果 404），`GET /retake-packet` 查发行端固定件并标注 `pending`/席端已知状态，两者均无副作用。成功保留、装妥、出件或失格后的同号同参请求在失答、重开乃至封报后都可复领；封报后不再新办改读或返听。串席串件、申请失格、同号异参或同席拍重复办理返回 409，坏件不改变已办理结果。

错误响应为 `{"error": "错误码", "message": "说明"}`。400 表示请求形状或 JSON 无效。422 表示参数、外场来件或覆盖引用不合规。404 表示未知场次、席位、拍位或原号。409 表示同号异参、冻结、冲突副本、缺少发行覆盖、不可收场或已关闭的新返听。503 表示发行入口离线。500 表示存储操作失败。使用 `--publisher-offline` 启动时，席端读写与发行库无关。

## 确定性回归

| 场景 | 原测试 |
| --- | --- |
| V1 固定双路发行 | `tests.test_release.ReleaseTests.test_freeze_and_issue` |
| V2 错块长保持原声 | `tests.test_release.ReleaseTests.test_bad_block_length` |
| V3 外场覆盖拒绝 | `tests.test_release.ReleaseTests.test_foreign_route_input` |
| V4 仅备路断源返听 | `tests.test_listening.ListeningTests.test_first_listen_from_backup` |
| V5 双路共享任次和本席静音 | `tests.test_listening.ListeningTests.test_shared_voice_and_local_mute` |
| V6 待收后以原号续办 | `tests.test_listening.ListeningTests.test_wait_for_first_packet` |
| V7 迟到件与重开保留原执 | `tests.test_listening.ListeningTests.test_receipt_survives_late_packet` |
| V8 班报保留实际播放 | `tests.test_close.CloseTests.test_sealed_actual_mix` |

同一套件还覆盖事务中途失败、断源点收、静音顺序、同幅异任次、正负幅值相抵、各席各拍隔离和重复初始化。真实音频硬件、编解码、连续流同步和跨场混音在排练范围之外。
