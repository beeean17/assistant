# Discord 카드: 배포와 확인

구조가 있는 최종 답변을 카드(Components V2)로 보내는 `discord_cards` 플러그인의 배포와 확인 절차다. 설계는 [Discord 출력 형식](../homeserver-hermes-architecture.md#discord-출력-형식)에 있다. Hermes 버전을 올린 뒤에도 이 절차를 다시 한다.

**완료 기준**

- [ ] 배포 출력에 `configure: installed plugin discord_cards`가 나오고 오류 없이 끝난다.
- [ ] 게이트웨이 로그에 `discord_cards: card rendering installed on the Discord adapter`가 있다.
- [ ] Discord에서 일정 질문과 비교 질문의 답이 카드로 온다.
- [ ] 짧은 대화형 답은 일반 메시지로 온다.
- [ ] 답변 앞의 도구 진행 줄(`⚙️ …`)은 일반 메시지로 그대로 뜬다.

## 1. 배포

```sh
deploy/deploy.sh
```

- `compose.yaml`에 `plugins/` 마운트가 추가되어 컨테이너가 새로 만들어진다.
- `configure.sh`가 플러그인을 `/opt/data/plugins/discord_cards`로 복사하고 `hermes plugins enable discord_cards`로 켠 뒤 게이트웨이를 재시작한다.
- `configure: plugin source /opt/plugins/… not found`가 나오면 컨테이너가 새로 만들어지지 않은 것이다. 서버에서 `docker compose -f deploy/compose.yaml up -d --force-recreate` 뒤 `deploy/hermes/configure.sh`를 다시 실행한다.

## 2. 로그 확인

```sh
ssh server 'docker logs --since 10m hermes 2>&1 | grep -i discord_cards'
ssh server 'docker exec hermes hermes plugins list | grep discord_cards'
```

| 로그 | 뜻 |
| --- | --- |
| `card rendering installed on the Discord adapter` | 정상 |
| `adapter lacks …; cards disabled` | Hermes 어댑터 구조가 바뀌었다. 답은 일반 메시지로 계속 나간다. `discord_cards/wiring.py`를 새 버전에 맞춰 고친다 |
| `card rejected, sending plain text` | Discord가 카드를 거절했다. 그 답은 일반 메시지로 나갔다. 함께 찍힌 오류 내용을 본다 |
| `could not build card, sending plain text` | 변환 코드 오류다. 그 답은 일반 메시지로 나갔다. 원문으로 테스트를 추가해 고친다 |

INFO 로그가 `docker logs`에 안 보이면 `~/assistant-data/logs/gateways/default/current`에서 찾는다.

## 3. Discord 확인

`/new`로 새 세션을 연 뒤 보낸다. 형식 규칙은 세션을 시작할 때 고정된다.

| 보내는 말 | 기대하는 결과 |
| --- | --- |
| 오늘 일정 보여 줘 | 카드. `##` 제목, 구분선, 30분 단위 세로 시간표(일정이 걸친 줄에 막대) |
| 샘플 A(3개, 완료)와 샘플 B(5개, 대기)를 비교해 줘 | 카드. 항목마다 한 행인 정렬된 표 |
| 고마워 | 일반 메시지 |

## 4. 끄기

카드 때문에 답이 이상하면 서버에서 플러그인을 끄고 재시작한다. 일반 메시지로 돌아간다.

```sh
ssh server 'docker exec hermes hermes plugins disable discord_cards && docker exec hermes hermes gateway restart'
```

다음 배포 때 `configure.sh`가 다시 켠다. 계속 꺼 두려면 `configure.sh`의 `PLUGINS`에서 `discord-cards/discord_cards`를 빼고 커밋한다.

## 5. 로컬 테스트

```sh
cd plugins/discord-cards && uv run pytest
```

테스트는 이미지와 같은 `discord.py`·`markdown-it-py` 버전으로 돈다. Hermes 이미지 버전을 올리면 서버에서 두 패키지 버전을 확인하고 `pyproject.toml`의 고정 버전과 `uv.lock`을 맞춘다.

```sh
ssh server 'docker exec hermes /opt/hermes/.venv/bin/python -c "import discord, markdown_it; print(discord.__version__, markdown_it.__version__)"'
```
