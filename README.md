# GenLayer Event Outcome Oracle

**이벤트 결과·당첨 오라클: 공식 발표 페이지 하나를 등록해 두면, "발표됐는가 / 이 핸들이 당첨됐는가"를 GenLayer 검증자들이 각자 페이지를 읽고 같은 답에 합의한 뒤에만 온체인에 확정하는 Intelligent Contract.**

**English overview** — An organizer registers the official announcement page of a giveaway, raffle or campaign. Anyone can then ask the oracle one question: *is this event announced, and did this handle/keyword win?* The contract fetches the official page with `gl.nondet.web.get`, turns the HTML into text deterministically, and has the model answer in a fixed one-line canonical form (`ANNOUNCED|WON|@dien6`). Validators reach agreement through `gl.eq_principle.strict_eq` on that canonical line — the exact bytes, not a vibe — so the stored outcome (`ANNOUNCED`/`PENDING`, `WON`/`NOT_WON`/`PENDING`) cannot drift between validator runs. Free-text model reasoning is deliberately kept out of the consensus value; the evidence sentence on-chain is derived by the contract from the agreed decision. Pinned to the GenLayer **v0.4.0** runner (`py-genlayer:kzybg95x1gn21dw72m7hyg0maaap04n4nx55j9yt6fkdqxtz6bz0`), dry-run on Studio's GenVM, **49 tests passing** on the real GenVM in `genlayer-test` direct mode, and deployed + settled on Studio with live validator consensus. Hardened after GenLayer Steward review: resolution slots use a length-prefixed, delimiter-safe key with `list_resolutions` filtering on the stored `event_id`, and a truncated page (8,000-char cap) can never lock in `NOT_WON`. Korean guide below.

---

## 1. 무엇을 만드는가

이벤트 주최자가 **공식 공지/발표 페이지 URL**을 등록하면, 참여자(또는 제3자)가 핸들·키워드를 넣어 결과를 물어볼 수 있는 오라클입니다.

- `register_event(event_id, title, official_url, expected_prize)` — 이벤트와 공식 발표 페이지를 등록합니다.
- `resolve_event_winner(event_id, handle_or_keyword)` — 검증자 합의로 두 가지를 확정합니다.
  - **발표 상태**: `ANNOUNCED` (당첨자 명단이 페이지에 있음) / `PENDING` (아직 발표 전)
  - **당첨 여부**: `WON` / `NOT_WON` / `PENDING`
  - 그리고 그 결정에서 **결정론적으로 생성된 근거 문장**을 함께 저장합니다.

## 2. 해결하는 문제

| 기존 방식 | 문제 |
|---|---|
| 운영자가 DM·댓글로 당첨자 개별 통보 | 발표 시점·명단을 제3자가 검증할 수 없고, 분쟁 시 근거가 남지 않음 |
| 프론트엔드/백엔드가 페이지를 긁어 판정 | 판정 주체가 한 곳이라 조작·오류를 반증할 수 없음. GenLayer 공식 가이드가 말하는 "도장만 찍는" 안티패턴 |
| 단일 LLM API 호출 | 같은 페이지라도 호출마다 답이 흔들릴 수 있고, 그 답을 그대로 믿어야 함 |
| 순수 결정론 컨트랙트 | "이 이름이 당첨자 명단에 있는가"는 HTML 구조·문구가 제각각이라 코드로 환원 불가능 |

이 컨트랙트는 **판정 자체를 합의 대상으로** 올립니다. 그리고 합의 대상은 자유 서술이 아니라 **정규화된 한 줄**입니다.

## 3. 왜 GenLayer 합의가 필요한가 — 그리고 왜 `strict_eq`인가

- 판정 대상이 **외부 페이지 + 자연어**입니다. 일반 스마트컨트랙트로는 표현할 수 없습니다.
- GenLayer 검증자는 리더의 답을 그대로 받지 않고 **같은 페이지를 각자 다시 읽고 다시 판정**합니다.
- 이때 자유 텍스트(설명·인용문)를 합의 대상으로 삼으면, 정직한 검증자끼리도 표현이 달라 합의가 계속 깨집니다. 그래서 프롬프트가 모델에게 **정확히 한 줄, 정해진 토큰만** 답하도록 강제하고, 컨트랙트가 그 줄을 **정규형(canonical)** 으로 바꿉니다.

```
모델 응답(자유도 허용)          정규형(합의 대상)
"announced | won | @Dien6"  →  "ANNOUNCED|WON|dien6"
"ANNOUNCED|NOT_WON|none"    →  "ANNOUNCED|NOT_WON|-"
```

`gl.eq_principle.strict_eq`는 리더와 검증자의 반환값을 **calldata 인코딩 바이트 단위로** 비교합니다. 즉 합의의 기준이 "비슷한 뜻인가"가 아니라 "같은 답인가"입니다. 대신 다음을 계약이 직접 강제합니다.

- 당첨자 표기가 요청한 핸들과 실제로 일치하는지(`dien`이 `dien6`에 부분일치하지 않도록 토큰 단위 비교)
- `PENDING` 발표에 `WON`이 붙는 모순, `ANNOUNCED`에 `PENDING`이 붙는 모순 거부
- JSON·여러 줄·설명문·코드펜스로 답하면 `[LLM_ERROR]`로 되돌림
- 이상한 답이면 **상태를 전혀 쓰지 않음** (합의 뒤에만 커밋)

온체인 근거 문장은 모델이 쓴 문장이 아니라 **합의된 결정에서 계약이 만든 문장**입니다. 그래서 근거가 검증자마다 달라질 여지가 없습니다.

## 4. 아키텍처

```
contracts/event_outcome_oracle.py
  ├─ EventOutcomeOracle(gl.contract.Contract)
  │    ├─ write: register_event / close_event / resolve_event_winner
  │    └─ view : get_event / get_resolution / list_events / list_resolutions / get_stats
  └─ helper: 결정론적 HTML→텍스트, 정규형 파서, 근거 문장 생성, 오류 분류
```

`resolve_event_winner`의 실행 순서:

1. **결정론적 가드** (합의 비용을 쓰기 전에 실패)
   - `event_id` 형식·존재, `handle_or_keyword` 길이(2~64자)·정규화 후 비어있지 않음
   - `event_id`/핸들에 구분자 `|` 금지(저장 키 경계를 깨뜨릴 수 있는 입력 차단)
   - 마감된 이벤트(`CLOSED`) 거부, 이미 최종 판정(`WON`/`NOT_WON`)된 슬롯 재조회 거부
   - 등록 한도(이벤트 300 / 판정 2,000) 확인
2. **비결정 영역** — `gl.eq_principle.strict_eq(leader_fn)`
   - `gl.nondet.web.get(url)`로 공식 페이지를 읽고, 상태 코드를 4xx=`[EXTERNAL]`, 5xx=`[TRANSIENT]`로 분류
   - HTML을 결정론적으로 텍스트화(`<script>/<style>` 제거, 태그 제거, 엔티티 디코드, 공백 정리, 8,000자 상한) — 모든 검증자가 **같은 입력**을 보게 함
   - `gl.nondet.exec_prompt(..., response_format="text")`로 한 줄 정규형을 받아 검증·정규화
   - **잘린 페이지 가드**: 텍스트가 8,000자를 넘어 잘렸는데 모델이 `NOT_WON`을 답하면 `[EXTERNAL]`로 되돌립니다. 명단 뒷부분을 못 본 상태에서 비당첨으로 **영구 확정**되는 것을 막고, 상태는 전혀 쓰지 않습니다(`WON`은 명단이 보이는 부분에 있으면 그대로 인정).
3. **합의 결과 방어적 재검증** — 정규형을 다시 파싱해 모순·불일치가 없는지 확인
4. **상태 커밋** — 여기까지 통과했을 때만 판정·카운터·이벤트 발표 상태 기록

## 5. 상태 설계

| 저장소 | 타입 | 내용 |
|---|---|---|
| `owner` | `Address` | 배포자 |
| `events` | `TreeMap[str, Event]` | `event_id, title, official_url, expected_prize, creator, status(OPEN/CLOSED), announcement(NONE/PENDING/ANNOUNCED), resolution_count, won_count` |
| `event_ids` | `DynArray[str]` | 등록 순서(목록 조회용) |
| `resolutions` | `TreeMap[str, Resolution]` | 키 = `str(len(event_id)) + ":" + event_id + "|" + 정규화 핸들` — 길이 접두로 이벤트 ID 경계를 고정해 서로 다른 (이벤트, 핸들) 조합이 충돌하지 않습니다. `announcement, result, evidence, attempts, resolver` |
| `resolution_keys` | `DynArray[str]` | 판정 키 순서(이벤트별 목록 조회용, 최대 200건 스캔) |
| `total_resolutions` / `total_wins` | `u256` | 전체 판정 수 / 전체 당첨 확정 수 |

- `@Dien6`, `dien6`, `  DIEN6  `는 **같은 슬롯**입니다(정규화 키).
- 최종 판정(`WON`/`NOT_WON`)은 재조회를 거부하고, `PENDING`만 나중에 다시 물어볼 수 있습니다. 발표가 나면 같은 슬롯이 `WON`/`NOT_WON`으로 갱신되고 `attempts`만 증가합니다.
- 이벤트는 `resolution_count`/`won_count`로 집계되고, `list_resolutions(event_id)`로 이벤트별 판정 목록을 봅니다(최대 100건, `truncated` 플래그). 목록은 키 접두 비교가 아니라 레코드에 저장된 `event_id` 필드로 걸러내므로, `a`/`a_b`처럼 한쪽이 다른 쪽의 접두인 이벤트 ID도 섞이지 않습니다.

### 메서드 요약

| 메서드 | 종류 | 설명 |
|---|---|---|
| `register_event(event_id, title, official_url, expected_prize="")` | write | 중복 ID·빈 입력·URL 스킴(http/https)·길이 검증 후 `OPEN`으로 등록 |
| `close_event(event_id)` | write | **등록자만**, 이미 마감이면 거부 |
| `resolve_event_winner(event_id, handle_or_keyword)` | write | 가드 → 웹+LLM 합의 → 상태 기록. `{event_id, handle, announcement, result, evidence, attempts, final}` 반환 |
| `get_event(event_id)` | view | 없으면 `{"found": false}` |
| `get_resolution(event_id, handle_or_keyword)` | view | 핸들 정규화 후 조회 |
| `list_events()` | view | `{total, returned, truncated, items[]}` |
| `list_resolutions(event_id)` | view | 이벤트별 판정 목록 |
| `get_stats()` | view | 이벤트 수·발표 완료 이벤트 수·판정 수·당첨 수 |

### 오류 분류

| 접두사 | 의미 | 검증자 비교 규칙 |
|---|---|---|
| `[EXPECTED]` | 결정론적 규칙 위반(빈 입력, 중복, 마감, 이미 확정) | 문자열 정확 일치 |
| `[EXTERNAL]` | 페이지 4xx / 본문에 읽을 텍스트 없음 | 문자열 정확 일치 |
| `[TRANSIENT]` | 네트워크 실패 / 5xx | 양쪽 다 일시 오류면 동의 |
| `[LLM_ERROR]` | 정규형이 아님, 모순, 다른 당첨자 표기 | 항상 불일치 → 새 리더로 재시도 |

## 6. 실제 검증 결과

### 6-1. genvm-lint

```
$ genvm-lint check contracts/event_outcome_oracle.py
{"ok":false,
 "lint":{"ok":false,"passed":2,"warnings":[
    {"code":"E014","msg":"Class 'Event' used in storage needs @allow_storage decorator","line":71},
    {"code":"E014","msg":"Class 'Resolution' used in storage needs @allow_storage decorator","line":85}]},
 "validate":{"ok":true,"contract":"EventOutcomeOracle","methods":8,"view_methods":5,"write_methods":3,"ctor_params":0}}
```

E014 두 건은 **알려진 오탐**입니다. 린터는 구식 `@allow_storage` 이름만 인식하는데, v0.3/v0.4 러너에는 `@allow_storage`가 없고 `@gl.storage.allow`만 존재합니다(러너 표준 라이브러리 `genlayer/storage/__init__.py`에서 `allow`만 export되는 것을 확인). 그 외 검사 2건과 SDK 의미 검증(메서드 8개, 생성자 파라미터 0개)은 모두 통과했습니다.

### 6-2. Studio GenVM 드라이런 (`gen_getContractSchemaForCode`)

지갑도 트랜잭션도 수수료도 없이, Studio의 v0.4.0 GenVM이 코드를 실제로 로드해 ABI를 돌려주는지 확인했습니다.

```
$ bash scripts/dryrun_schema.sh
{"jsonrpc":"2.0","result":{"ctor":{"params":[],"kwparams":{}},"methods":{
  "close_event":{...},"get_event":{...},"get_resolution":{...},"get_stats":{...},
  "list_events":{...},"list_resolutions":{...},"register_event":{...},
  "resolve_event_winner":{"params":[["event_id","string"],["handle_or_keyword","string"]],"ret":"dict",...}}}}
```

- 결과 원문: [`docs/studio-schema-response.json`](docs/studio-schema-response.json)
- `register_event`는 `expected_prize` 기본값까지 노출되고, `resolve_event_winner`/조회 메서드 반환형은 `dict`로 잡힙니다.
- 파이썬 `urllib`로 같은 요청을 보내면 Cloudflare가 막는 경우가 있어 `curl` 스크립트로 보냅니다.

### 6-3. 테스트 (실제 GenVM, `genlayer-test` direct 모드)

```
$ pytest tests/ -q
.................................................                        [100%]
49 passed in 3.39s
```

- 실제 v0.4.0 GenVM에 컨트랙트를 올려 실행하고 **웹/LLM 호출만 모킹**했습니다. 검증 대상은 컨트랙트 로직(가드·상태 전이·합의 후 커밋·HTML 추출·정규형 파싱·오류 분류)입니다.
- 커버리지: 등록/중복/빈 입력/URL 스킴, 구분자 `|` 포함 입력 거부, 길이 접두 키로 `a`/`a_b` 교차 덮어쓰기 방지(`list_resolutions` 필터 포함), 8,000자 초과 페이지에서 `NOT_WON` 거부·`WON` 허용, 등록자만 마감, `ANNOUNCED+WON`, `ANNOUNCED+NOT_WON`, `PENDING → 나중에 발표되어 WON`(attempts 2, 슬롯 1개 유지), 최종 판정 재조회 거부, 핸들 표기 통일, 한글 키워드, 키워드가 당첨 항목 안에 있는 경우, 부분 토큰 불일치 거부, 짧은/빈 핸들, 없는 이벤트, 마감된 이벤트, HTML 태그·속성 제거(모델이 원본 마크업을 못 보는지 역검증), script만 있는 페이지, 404/503 분류, 엔티티 디코드, 잘못된 모델 응답 10종, 목록/통계.
- **합의(다중 검증자) 자체는 direct 모드에서 재현할 수 없습니다.** `strict_eq`의 검증자는 검증자마다 샌드박스 VM을 spawn하는데 direct 모드는 이 spawn을 에뮬레이트하지 않습니다(`direct_vm.run_validator()` 재생 불가). 그래서 다중 검증자 합의는 아래 6-4의 Studio 실배포로 확인했습니다.

### 6-4. Studio 실배포 + 실합의 (studionet, Normal Full Consensus)

| 항목 | 값 |
|---|---|
| 컨트랙트 주소 | `0xb6F506e68931c3e1c343FC1562b4456EF0824b76` |
| Deploy tx | `0x1768c4cbbf60286faf31104e3b163cc68f33eaf0b68843067ff577ba6c43c93d` |
| 실행 환경 | Studio v0.123.7 / studionet / Execution Mode **Normal (Full Consensus)** / 내장 계정 `0x13d32a24df7c4c852bfa30afb1117ff03b011fd4` |
| Explorer | <https://explorer-studio.genlayer.com/address/0xb6F506e68931c3e1c343FC1562b4456EF0824b76> |

6건 전부 **FINALIZED / GenVM SUCCESS / Consensus Accepted**:

| # | 호출 | 트랜잭션 |
|---|---|---|
| 1 | Deploy | `0x1768c4cbbf60286faf31104e3b163cc68f33eaf0b68843067ff577ba6c43c93d` |
| 2 | `register_event("openbuild-week-3", …)` | `0xf8cbd5ce5abe3e0ade96f800d2a2dc4b7b4e126cf1bc8805978c1a6cd64b128b` |
| 3 | `resolve_event_winner("openbuild-week-3", "@dien6")` | `0x101f0820f06a78133d70080933eae5b5ef68858651040ad53cb7e941ad2aeb99` |
| 4 | `resolve_event_winner("openbuild-week-3", "@minsu_park")` | `0xabcc2d079f955e36f5e18c736c62218b4ea34463d483d1e46f4bf20153d092aa` |
| 5 | `register_event("openbuild-week-4", …)` | `0x9f98ca62c180d7d100083fd073e26be402feea036cb1f7977a9b0c30e7cf6aa3` |
| 6 | `resolve_event_winner("openbuild-week-4", "dien6")` | `0xf87b4d8eb70de3c70c3b29f3b6b814bf221895a570cedbb663e0ed78e62484f9` |

온체인에서 읽은 실제 결과:

```json
// get_resolution("openbuild-week-3", "@dien6")
{"found": true, "event_id": "openbuild-week-3", "handle": "dien6",
 "announcement": "ANNOUNCED", "result": "WON", "final": true, "attempts": 1,
 "evidence": "official page announces the winners of 'GenLayer Open Build Week 3 giveaway' and the winner list contains 'dien6'"}

// get_resolution("openbuild-week-3", "@minsu_park")
{"announcement": "ANNOUNCED", "result": "NOT_WON", "final": true,
 "evidence": "official page announces the winners of 'GenLayer Open Build Week 3 giveaway' and the winner list does not contain 'minsu_park'"}

// get_resolution("openbuild-week-4", "dien6")   ← 아직 발표 전 페이지
{"announcement": "PENDING", "result": "PENDING", "final": false,
 "evidence": "official page shows no winner announcement yet for 'GenLayer Open Build Week 4 giveaway'"}

// get_stats()
{"total_events": 2, "announced_events": 1, "total_resolutions": 3, "total_wins": 1}
```

같은 페이지·같은 이벤트에서 **당첨자와 비당첨자를 실제로 구분**했고(`WON` 1 / `NOT_WON` 1), 발표 전 페이지는 `PENDING`으로 남겨 재조회 가능 상태로 두었습니다. 테스트에 쓴 "공식 발표 페이지"는 이 저장소의 [`examples/`](examples/)에 공개된 공지 형식 문서입니다(raw.githubusercontent.com에서 HTTP 200 `text/plain`으로 제공).

### 6-4b. Steward 반영본 재배포 (2026-12-14, studionet)

Steward 리뷰 반영 후의 수정본을 같은 Studio 계정으로 다시 배포했습니다.

| 항목 | 값 |
|---|---|
| 컨트랙트 주소 | `0xf01b7a4605e5A1C4dF3049579F55146127F8A650` |
| Deploy tx | `0x5a427d6ccc6f2ffc8e17193f7ce327eaac3531f788f4acda1e0d290a4a1ac10a` |
| 실행 환경 | Studio v0.123.9 / studionet / **Normal (Full Consensus)** / 내장 계정 `0x13d32a24df7c4c852bfa30afb1117ff03b011fd4` |
| 결과 | **FINALIZED · GenVM SUCCESS · Consensus Accepted** (검증자 5, 회전 0, 2026-12-14 09:26:38) |
| Explorer | <https://explorer-studio.genlayer.com/address/0xf01b7a4605e5A1C4dF3049579F55146127F8A650> |

배포 후 온체인 호출 확인(Studio RPC `gen_call`, 읽기):

```json
// get_stats()
{"owner": "0x13d32a24df7c4c852bfa30afb1117ff03b011fd4", "total_events": 0,
 "announced_events": 0, "total_resolutions": 0, "total_wins": 0}

// list_events()
{"total": 0, "returned": 0, "truncated": false, "items": []}
```

쓰기 경로(`register_event`)는 Studio `sim_call` 시뮬레이션으로 실행해 `execution_result: SUCCESS`와 저장소 변경 14개 슬롯을 확인했습니다. 외부 SDK 클라이언트에서의 실 트랜잭션 전송은 Studio의 수수료 봉투 요구(`FeesDistributionMissing`)로 네트워크 단계에서 거부되어, 실 쓰기·합의는 Studio UI 세션에서 확인하는 경로로 남깁니다(직전 배포 `0xb6F5…4b76`에서 6건 FINALIZED로 확인한 경로와 동일).

### 6-5. Steward 리뷰 반영 (수정본)

GenLayer Steward 리뷰에서 지적된 두 가지를 계약과 테스트에 반영했습니다.

| 지적 | 반영 | 회귀 테스트 |
|---|---|---|
| 판정 저장 키가 `event_id + "|" + handle` 이라 구분자·접두 충돌에 취약하고, `list_resolutions`도 키 접두로 걸렀음 | 키를 `str(len(event_id)) + ":" + event_id + "|" + handle` 로 바꿔 이벤트 ID 경계를 길이로 고정하고, 등록·조회 입력에서 `|` 를 거부. `list_resolutions` 는 레코드의 `event_id` 필드로 필터 | `test_delimiter_bearing_event_id_and_handle_rejected`, `test_isolated_resolution_keys_cannot_cross_overwrite` |
| 8,000자에서 페이지가 잘리면 명단 뒷부분의 당첨자를 못 보고 `NOT_WON` 으로 영구 확정될 수 있음 | 잘림 여부를 `_extract_page_content` 가 함께 반환하고, 잘린 페이지에서 `NOT_WON` 이면 `[EXTERNAL]` 로 되돌려 상태를 쓰지 않음. `WON` 과 `PENDING` 은 종전대로 | `test_truncated_page_rejects_false_not_won`, `test_truncated_page_allows_won_if_winner_found_in_visible_portion` |

검증: `genvm-lint`(E014 오탐 2건 외 통과·SDK 검증 메서드 8개) / `pytest` **49 passed**.

## 7. Studio에서 5분 만에 테스트하기

> 필요한 것: 웹 브라우저와 GenLayer Studio 계정(지갑 연결은 선택, Studio 테스트는 무료).

1. **접속** — <https://studio.genlayer.com> 을 열고 오른쪽 위에서 로그인/지갑 연결을 합니다.
2. **파일 올리기** — 왼쪽 **Contracts** → **Add From File** 로 이 저장소의 `contracts/event_outcome_oracle.py` 를 업로드합니다.
3. **Deploy** — 왼쪽 **Run and Debug** 로 이동합니다. 생성자 파라미터가 없으므로 Constructor Inputs는 비어 있습니다. Execution Mode는 **Normal (Full Consensus)** 로 두고 **Deploy** 를 누릅니다.
4. **배포 확정 확인** — Transactions 목록에서 트랜잭션이 **FINALIZED** 이고 GenVM Result가 **SUCCESS** 인지 확인합니다. 해시만 나왔다고 성공이 아닙니다.
5. **이벤트 등록** — `register_event` 를 펼쳐 아래 값을 넣고 **Send Transaction**.

   | 필드 | 값 |
   |---|---|
   | `event_id` | `openbuild-week-3` |
   | `title` | `GenLayer Open Build Week 3 giveaway` |
   | `official_url` | `https://raw.githubusercontent.com/dn0574/genlayer-event-oracle/main/examples/openbuild-week-3-winners.txt` |
   | `expected_prize` | `GenLayer hoodie + 50 GEN` |

6. **당첨 조회** — `resolve_event_winner` 에 `openbuild-week-3` / `@dien6` 을 넣고 **Send Transaction**. 웹 읽기 + LLM 판정 + 검증자 합의라 수십 초 걸립니다. 트랜잭션 상세의 **Consensus** 로그에서 `Reached consensus → FINALIZED` 를 확인합니다.
7. **결과 확인** — Read Methods의 `get_resolution` 에 `openbuild-week-3` / `@dien6` 을 넣고 **Call Contract** → `"result": "WON"`. 비당첨 예시는 `@minsu_park` → `"NOT_WON"`, 발표 전 예시는 `openbuild-week-4` / `dien6` → `"PENDING"`.
8. **음성 경로 확인(선택)** — `register_event` 로 `openbuild-week-4` + `examples/openbuild-week-4-pending.txt` 를 등록하고 조회하면 `"result": "PENDING"` 이고 `final: false` 입니다.

## 8. 로컬에서 실행·테스트

```bash
# 1) 개발 도구
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
pip install -U --pre genvm-linter        # v0.4 핀용 린터는 아직 pre-release

# 2) 정적 검사
genvm-lint check contracts/event_outcome_oracle.py

# 3) 드라이런(지갑 불필요)
bash scripts/dryrun_schema.sh

# 4) 테스트 — 실제 GenVM을 내려받아 실행합니다(첫 실행 시 수백 MB, 이후 캐시)
pytest tests/ -q
```

`conftest.py` 가 `GENVM_VERSION=v0.6.0-rc14` 를 고정해, 새 GenVM 릴리스가 나와도 같은 러너로 재현됩니다.

## 9. 파일 구조

```
contracts/event_outcome_oracle.py     # Intelligent Contract (v0.4.0 핀, 669줄)
tests/test_event_outcome_oracle.py    # 49개 pytest (genlayer-test direct 모드)
examples/openbuild-week-3-winners.txt # 실배포 테스트에 쓴 공지 예시(발표 완료)
examples/openbuild-week-4-pending.txt # 실배포 테스트에 쓴 공지 예시(발표 전)
conftest.py                           # GENVM_VERSION 고정
scripts/dryrun_schema.sh              # Studio gen_getContractSchemaForCode 드라이런
docs/studio-schema-response.json      # 드라이런 실제 응답(증거)
requirements-dev.txt
```

## 10. 알려진 한계

- **테스트의 LLM·웹은 모킹입니다.** 계약 로직은 실제 GenVM에서 검증했지만, 판정 품질은 실제 모델에 달려 있습니다. 다중 검증자 합의는 Studio 실배포로 확인했습니다.
- **`strict_eq`는 정직한 검증자끼리도 답이 갈리면 재시도합니다.** 정규형을 최대한 좁혀 갈릴 여지를 줄였지만, 페이지가 매우 애매하거나 "발표"와 "예고"가 한 페이지에 섞여 있으면 합의가 반복 실패할 수 있습니다. 그때도 상태는 바뀌지 않습니다.
- **자유 텍스트 근거는 저장하지 않습니다.** 합의 드리프트를 막으려고 근거 문장을 결정에서 생성하므로, "페이지의 어느 줄" 같은 인용은 남지 않습니다.
- **당첨자 명단에 핸들이 정확히 적혀 있어야** `WON`이 됩니다. 닉네임이 다르게 적혔거나(예: 이름만 기재) 이미지로만 올라간 명단은 판정할 수 없습니다.
- **로그인·페이월·봇 차단 페이지는 취약합니다.** 4xx는 `[EXTERNAL]` 오류로 되돌아가고 판정이 만들어지지 않습니다(텍스트만으로 추정하지 않음).
- **한 이벤트·한 핸들당 최종 판정 1개**입니다. 발표 후 명단이 정정되어도 이미 확정된 `WON`/`NOT_WON`은 다시 물을 수 없습니다(설계상 확정성 우선). 정정이 필요하면 새 이벤트 ID로 등록하는 방식입니다.
- **페이지 텍스트 상한 8,000자**입니다. 명단이 아주 긴 페이지는 뒷부분 당첨자가 잘릴 수 있어, 잘린 페이지에서 `NOT_WON`이 나오면 확정하지 않고 `[EXTERNAL]` 오류로 되돌립니다(잘못된 비당첨 확정 방지). 그 경우 판정은 남지 않으므로 더 짧은 공지 페이지로 다시 물어야 합니다.
- **이미지·PDF 명단 미지원**, 텍스트/HTML만 다룹니다.
- **프롬프트 인젝션은 완화이지 차단이 아닙니다.** 페이지 안의 지시문을 무시하라고 프롬프트에 명시하고, 토큰 단위 일치·모순 검사·검증자 재평가로 막지만 100%를 주장하지 않습니다.
- **러너 핀은 네트워크별입니다.** 이 컨트랙트는 Studio(studionet)·Testnet Bradbury Phase 3용 v0.4.0 핀입니다. 다른 네트워크에 올릴 때는 그 네트워크의 러너로 드라이런을 다시 확인해야 합니다.

## 11. 다음 단계 아이디어

1. **발표 감시** — `PENDING` 상태 이벤트를 정해진 주기로 재조회해 `WON`/`NOT_WON`으로 자동 전환(별도 스케줄러 + 이 컨트랙트 호출).
2. **다중 출처 합의** — 주최자 공지 + 커뮤니티 공지 2곳을 함께 읽고 불일치 시 `PENDING` 유지.
3. **당첨자 명단 해시 앵커링** — 읽은 페이지 텍스트의 해시를 저장해 "그때 그 페이지"를 사후 검증.
4. **수령 확인** — 당첨자가 수령 정보를 제출하면 `CLAIMED` 상태로 전이(개인정보는 오프체인, 해시만 온체인).
5. **`gl.event`** 로 `EventRegistered` / `OutcomeResolved` 이벤트를 내보내 인덱서·프론트엔드가 구독.
