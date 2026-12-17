# MCPBudget Phase 2.1: corrective patch

**Вердикт: READY FOR INDEPENDENT RE-ACCEPTANCE.**

Это отчёт об исправлении, а не независимая приёмка. Phase 3 не начата. Модель выполнения: **GPT‑6.3 Astra, режим persistent**.

## Ревизии и объём

- Исходная ветка: `fix/reliability-phase-2`, HEAD `0c57682834da5e6b1ced53b933e568cc8e9761d7`. Проверенная реализация Phase 2: `2531afd99e138acc905dd3a308e634b2b6209d9e`, предок HEAD.
- Отдельная локальная ветка: `fix/reliability-phase-2-corrective`. Worktree: `~/Documents/mcpbudget-phase2-corrective`.
- Полный итоговый SHA **реализации, которую собирали и тестировали**: `54477481aec213ac3bd18ee6bfdf02e442520a01`. Отчёт добавлен отдельным коммитом; полный SHA документационного HEAD приведён в `revision.txt` архива.
- Существующие рабочие копии не изменены. Не выполнялись push, merge, выпуск тега, релиз, удалённый workflow и публикация. Никаких новых зависимостей.

| SHA | Коммит |
| --- | --- |
| `77024117ffdec333fb90fb68d9b83ad439530a03` | `fix(cli): prevent implicit group help from polluting JSON usage output` |
| `196523b7ddc73a71cd88a5afd4af2da33d60ec62` | `fix(benchmarks): validate positive trial coverage against experiment plan` |
| `54477481aec213ac3bd18ee6bfdf02e442520a01` | `fix(benchmarks): reject invalid catalog measurements` |

Код и тесты: 6 файлов, 754 добавленные и 29 удалённых строк; 51 новый pytest-кейс. В `corrective.patch` лежит diff реализации, без документационного коммита.

## P1-01. Неявная справка загрязняла машинный stdout

- **Первопричина:** Typer вызывает `ctx.get_help()`, когда формирует `NoArgsIsHelpError`; Rich успевает напечатать справку до обработки ошибки на верхнем уровне.
- **До:** `mcpbudget --json workload` вернул 2, а stdout содержал справку перед JSON. Полный stdout не парсился. Для `mcpbudget workload --json` существовал путь без лишней справки.
- **Исправление:** общий класс Typer-группы проверяет отсутствие обязательной подкоманды до формирования неявной справки, только при активном JSON-режиме и обычном разборе. Разбор останавливается до обработчиков; нет пути, запускающего MCP из такой команды. Сохранены наследование JSON, явная справка, текстовый режим, версия, `--` и аргумент-литерал `--json`.
- **Альтернативы:** не подавляли stdout, не удаляли справку постфактум, не вводили исключение для `workload` и не расширяли предварительный разбор.
- **Файлы:** `src/mcpbudget/_cli_usage.py`, `src/mcpbudget/cli.py`, `tests/integration/test_cli_json_usage.py`.
- **После:** exit 2, пустой stderr, ровно один JSON с `error.code = "usage"`. Из 11 новых реальных subprocess-кейсов 3 падали на исходном коде и все 11 прошли после исправления; весь CLI-набор: 46/46. Ещё по 21 CLI-кейсу выполнено непосредственно на двух чистых установках. Зависимость от поведения Typer сохраняется; изменение ограничено веткой неявного help.

## P1-02. Структурно валидная неполная серия принималась за полный опыт

- **До:** из сохранённого paginated-результата оставили один настоящий trial в каждом ряду, обнулили прогрев и пересчитали статистики и тайминги; существующий читатель v2 принял этот артефакт. Суммаризатор до исправления вернул 0 и обновил summary и обычным Python, и `python -O`.
- **Исправление:** после структурного чтения v2 проверяется компактный контракт трёх конкретных федеральных конфигураций: точный перечень сценариев, инструмент, размер, число и порядок реальных плановых аргументов вызовов, 3 измеряемых trials, заявленный 1 прогрев, `sample_count`, сохранённые тайминги и успешность каждого trial при точном числе записей. Все четыре отрицательных контроля проходят прежнюю отдельную проверку 1/0 с конкретными причинами до расчёта показателей.
- **Альтернативы:** глобальное требование 3/1 сломало бы корректные v2 и отрицательные контроли. Не добавляли общий план-движок, новый формат, зависимость пакетирования от дополнительных манифестов или сверку с меняющимся внешним сервером. Малый контракт выведен из имеющихся `workload-*.toml`; менять эксперимент теперь нужно вместе с этим контрактом.
- **Файлы:** `benchmarks/federal-regulations/summarize.py`, `tests/unit/test_federal_summary_inputs.py`.
- **После:** тот же вход даёт exit 1, `expected 3 measured trials`; существующий файл не изменяется. До исправления 18 из 26 новых кейсов обнаруживали дефект, 8 соседних структурных и положительных контролей проходили; после прошли 44 теста вместе с прежними проверками benchmark. Проверены 1/2/4 повторов, 0/2 прогрева, пропуск, дубликат и лишний сценарий, неправильный размер вызовов и перестановка страниц, в том числе под `-O`. Серию, укороченную только в одном ряду/странице, нельзя сделать структурно валидной в v2 из-за обязательной общей методики повторов отчёта: отдельные тесты фиксируют, что её отклоняет сам читатель. Равномерно укороченные серии и изменённый порядок проверяются уже после успешного структурного чтения.
- **Граница доказательств:** эти проверки подтверждают внутреннюю структуру и заявленный план. Агрегаты v2 не удостоверяют, что заявленный прогрев или измерение реально выполнялись. Семантика v2 и fingerprints не менялась.

## P1-03. Отрицательные и недостоверные метрики каталога проходили в summary

- **До:** копия сохранённого `inspect-upstream.json` с `total_schema_tokens = -123` была принята, итоговая сводка переписана с отрицательным числом. Оба режима Python вернули 0.
- **Исправление:** оба inspect-отчёта проходят строгое чтение JSON и валидацию формата 1, обязательных полей, целых типов без bool, границ счётчиков, инвентаря/уникальности, размеров и сопоставимости методик. Байты определяются компактным JSON-массивом: два байта скобок, байты определений и разделяющие запятые. Токены считаются на всём массиве отдельно от каждого определения; их сумму не приравниваем и не вычисляем из неполных inspect-отчётов. Проверяются обоснованные границы доступных токенных счётчиков. Ноль допустим для неотрицательных счётчиков; пустой каталог содержит 2 байта, поэтому ноль байтов невалиден.
- **Альтернативы:** snapshot-валидатор неприменим целиком: CLI inspect не хранит определения и обязательные snapshot-хеши. Переиспользованы существующие строгие типы, границы и разбор; не добавлена новая формула подсчёта.
- **Файлы:** `benchmarks/federal-regulations/summarize.py`, `tests/unit/test_federal_catalog_validation.py`.
- **После:** exit 1, диагностика `inspect-upstream.json: invalid field total_schema_tokens`; исходная summary не изменяется. Все 14 новых тестов были красными на исходной ревизии и зелёными на исправленной. В subprocess-кейсах оба режима Python проверяют типы и ложные числовые значения, отсутствующие поля, нули, агрегаты, несовместимую методику, сломанный JSON и неожиданные структуры. Диагностика указывает известный файл/поле, а не копирует значения из испорченного файла.

## Результаты проверок

| Среда | Полный pytest |
| --- | --- |
| macOS ARM64, Python 3.11.15 | 377 passed (211.27s (0:03:31)) |
| macOS ARM64, Python 3.12.16 | 377 passed (216.37s (0:03:36)) |
| macOS ARM64, Python 3.13.12 | 377 passed (200.00s (0:03:19)) |
| macOS ARM64, Python 3.14.6 | 377 passed (207.87s (0:03:27)) |
| Linux ARM64, Python 3.12.16 | 377 passed (360.03s (0:06:00)) |
| Чистая распакованная sdist, macOS ARM64, Python 3.12.16 | 377 passed (218.17s (0:03:38)) |

- Ruff check, Ruff format (88 файлов), Mypy (20 файлов), `uv lock --check --offline`, git diff check: прошли.
- Из чистого Git-архива собраны wheel и sdist версии 0.1.1 в офлайн-режиме; `twine check --strict` прошёл на обоих. В каждой из двух независимых чистых установок подтверждено, что импорт идёт из установленного пакета, прошли 21 CLI-сценарий, `inspect`, каталоговый `check` и матрица ниже.
- Проверены существующие контракты Phase 1, сгенерированный каталог, старые несовместимые tree-артефакты и release binding штатными тестами; код v2, упаковка, скрипты и workflow release gate не менялись.
- `normal`: exit 0, live = offline. `inflated`: exit 1, только `budget` / `max_growth_tokens` при корректном результате. `missing`: exit 1, только `correctness` / `count`. Несовместимый план: exit 2, `incompatible`. Зафиксированы обе установки; исходный baseline байт в байт не изменился.
- Штатная Federal Regulations `summary.json` с сохранёнными результатами совпала **байт в байт** при обычном Python и `python -O`; перезаписи исторических файлов не было. Бенчмарк проверяли на сохранённых синтетических отчётах, не на новом сетевом измерении.

| Что | SHA-256 |
| --- | --- |
| Baseline Phase 1 | `50315de2c622012c26bfd1da285e433b3a3d8190aab9d8763c19f7b4fe3396ac` |
| Историческая и обе заново рассчитанные summary | `a795e7f5dd29ff7d5397bfeb0cb2a60c83c8d4e76810ada0becdef9ae25c9812` |
| `mcpbudget_cli-0.1.1-py3-none-any.whl` | `54d8b2206c24c46807fb3e49180ff530502fafba9a54af2d49187bf1a1bf23bf` |
| `mcpbudget_cli-0.1.1.tar.gz` | `2c214188fe5931dc63099e1d3761a3de4e11ba364d6393adb1fe8dc67d8f7bfc` |

## Происхождение доказательств и непроверенное

`PHASE-2-INDEPENDENT-REVIEW.md`, `PHASE-2-INDEPENDENT-EVIDENCE.zip` и независимо собранные пакеты Phase 2 не были доступны. Исходные независимые `trial.py`, `partial.json` и точный их список CLI-команд не использованы и не изменялись. Три описанных в задании сценария самостоятельно воспроизведены на точном исходном SHA. Файлы `reproduce-benchmark.py`, `partial.json` и `bad-catalog.json` в нашем архиве — **реконструкции**, не чужие оригиналы. На повторной независимой приёмке стоит запустить оригинальный комплект, если он доступен. Windows, Linux x86_64, удалённый GitHub Actions, удалённые release protections и боевой выпуск не проверялись.

## P2: backlog

1. Изоляция `PYTEST_ADDOPTS` в sdist-проверке.
2. Запрет повторяющихся записей tar.
3. Запрет неоднозначных ключей JSON в release receipt и manifest.
4. Строгие integer-поля отдельных значений manifest (без bool).
5. Снижение зависимости CLI от внутренних интерфейсов Typer.
6. Матрица Windows, Linux x86_64 и удалённый GitHub Actions.

Порядок страниц в конкретном федеральном benchmark закрыт попутно при проверке точных канонических аргументов; на структурно валидной перестановке добавлен регрессионный тест. Release gate и упаковка не менялись. Workload strict, Evidence v3 и пиковые бюджеты не входят в этот этап.

## Команды повторной приёмки

Распакуйте архив доказательств в отдельный каталог. Чистый worktree на первую и последнюю ревизии лучше готовить отдельно; ниже переменные `BASE_TREE`, `FIX_TREE` и `EVIDENCE` означают абсолютные пути.

~~~bash
(cd "$BASE_TREE" && uv sync --offline --locked --python 3.12)
(cd "$FIX_TREE" && uv sync --offline --locked --python 3.12)
case_dir="$(mktemp -d)"
mkdir "$case_dir/evidence"
(cd "$BASE_TREE" && .venv/bin/python "$EVIDENCE/reproduce-benchmark.py" "$case_dir" before)
(cd "$FIX_TREE" && .venv/bin/python "$EVIDENCE/reproduce-benchmark.py" "$case_dir" after)
(cd "$BASE_TREE" && .venv/bin/mcpbudget --json workload) >"$case_dir/cli-before.stdout" 2>"$case_dir/cli-before.stderr"
(cd "$FIX_TREE" && .venv/bin/mcpbudget --json workload) >"$case_dir/cli-after.stdout" 2>"$case_dir/cli-after.stderr"
python -m json.tool "$case_dir/cli-after.stdout"
~~~

В двух CLI-вызовах ожидается 2 (не используйте для этого блока `set -e`); первый stdout не парсится, второй парсится целиком, stderr пуст. Для проверки штатной summary и установки, из нового worktree:

~~~bash
cp -R benchmarks/federal-regulations/results "$case_dir/normal"
cp -R benchmarks/federal-regulations/results "$case_dir/optimized"
.venv/bin/python benchmarks/federal-regulations/summarize.py "$case_dir/normal"
.venv/bin/python -O benchmarks/federal-regulations/summarize.py "$case_dir/optimized"
cmp benchmarks/federal-regulations/results/summary.json "$case_dir/normal/summary.json"
cmp benchmarks/federal-regulations/results/summary.json "$case_dir/optimized/summary.json"
env -u PYTEST_ADDOPTS .venv/bin/python -m pytest -q
uv lock --check --offline
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/mypy src scripts benchmarks/federal-regulations/summarize.py
uv build --offline --no-sources --out-dir "$case_dir/dist"
env -u PYTEST_ADDOPTS .venv/bin/python scripts/check_sdist.py "$case_dir/dist/mcpbudget_cli-0.1.1.tar.gz" --offline
PYTHONPATH="$PWD" .venv/bin/python "$EVIDENCE/installed-cli-matrix.py" "$case_dir/dist" "$case_dir/evidence"
(cd "$EVIDENCE" && shasum -a 256 -c SHA256SUMS)
~~~

`installed-cli-matrix.py` в отдельном процессе дополняет неизменённый release smoke и вызывает реальный установленный CLI без `PYTHONPATH`. Логи, входные контроли, stdout/stderr/exit, контрольные суммы и сами локальные пакеты приложены к `PHASE-2-CORRECTIVE-EVIDENCE.zip`.
