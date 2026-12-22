---
{
  "schema": "wellmanifest.docs/document/v1",
  "id": "task-routing",
  "kind": "analysis",
  "version": 1,
  "title": "Które zadania można wykonać bez modelu albo małym modelem",
  "status": "draft",
  "owner": "semcod/benefit",
  "scope": "repository",
  "created": "2026-12-22",
  "updated": "2026-12-22",
  "review_after": "2027-03-22",
  "source_revision": "d6afe0f8d389f19407bc7e5d632594007ae14b72",
  "affected_repositories": ["semcod/benefit", "semcod/goal", "semcod/nfo", "dockuri/procache"],
  "evidence": ["https://github.com/semcod/goal/pull/264", "https://github.com/semcod/goal/issues/262", "https://github.com/semcod/nfo/pull/15", "https://github.com/dockuri/procache/pull/35"]
}
---

# Analiza: Które zadania można wykonać bez modelu albo małym modelem

<!-- docs:section question -->
## Question

Jak kierować tickety Planfile, żeby tylko trudna praca trafiała do dużego modelu?

<!-- docs:section scope -->
## Scope

3531 niezamkniętych zadań z lokalnych kolejek Planfile z 2026-12-22, policzonych po scaleniu powtórzeń w obrębie projektu.
Dokument wymienia tylko repozytoria publiczne.

<!-- docs:section method -->
## Method

`benefit plan` dzieli zadania według stałych reguł na tytułach. Trasę `refactor` sprawdzono na jednej funkcji,
a wynik modelu porównano z oryginałem na wygenerowanych danych. Narzędzia uruchomiono na pojedynczych przykładach.

<!-- docs:section evidence -->
## Evidence

Podział zadań:

| Trasa | Zadania | Udział |
|---|--:|--:|
| `agent`: agent kodujący albo człowiek | 2056 | 58% |
| `batch`: to samo zadanie w co najmniej 5 projektach | 1109 | 31% |
| `refactor`: jedna funkcja, zachowanie bez zmian | 352 | 10% |
| `tool`: gotowe polecenie | 14 | 0,4% |

Trasa `batch` to tylko 18 różnych zadań. Największe czekają w 138, 134 i 129 projektach.

Próba trasy `refactor` na `extract_image_meta` w `semcod/nfo`: GitEv przygotował zlecenie,
a `deepseek/deepseek-v4.1-flash-1214` odpowiedział w około 3 sekundy. Wszystkie testy projektu przeszły.
Porównanie na 45 200 wygenerowanych danych wykryło jednak zmienioną kolejność pól dla JPEG.
Po ręcznej poprawce różnic nie było.

Narzędzia sprawdzone na pojedynczych przykładach:

| Narzędzie | Wynik |
|---|---|
| `ruff`, `prefact scan` | działają bez modelu; prefact zgłasza też fałszywe alarmy |
| `gitev.slm extract` i `compare` | wydzielanie kodu i porównywanie zachowania bez modelu |
| `apifit --operation` | stałe konwersje danych (JSON, JSONL, CSV) bez sieci |
| `nlp2uri` | proste polecenie zamienił poprawnie, polecenie o zgłoszeniach GitHub błędnie |
| `nlp2cmd` | nie rozpoznał „show git status” |
| `redsl` | nie uruchomił się: brak własnego modułu |
| `oqlos` | język testów sprzętu; nie pasuje do zadań na kodzie |

<!-- docs:section facts -->
## Facts

- Trasa `batch` zbiera 31% zadań w 18 wspólnych pracach.
- Testy projektu przepuściły zmianę modelu, która nie zachowywała kolejności pól. Wykryło ją porównanie zachowania.

<!-- docs:section hypotheses -->
## Hypotheses

- Jeden skrypt na wspólną pracę oszczędzi więcej niż szybszy model. Nie zmierzono jeszcze, ile zadań `batch` naprawdę ma to samo rozwiązanie.
- Reguły są dziś pewniejsze niż tłumaczenie poleceń na DSL. Próba była mała.

<!-- docs:section limitations -->
## Limitations

Reguły czytają tylko tytuły. Trasa wskazuje pierwszą próbę, a nie gwarancję wykonania.
Wspólny tytuł nie zawsze oznacza wspólną przyczynę, na przykład przy testach, które się zawieszają.
Część zadań `refactor` dotyczy JavaScriptu albo zbyt długich funkcji, których GitEv nie obsłuży.
Próba z modelem objęła jedną funkcję, a narzędzia po jednym lub kilku poleceniach.

<!-- docs:section recommendations -->
## Recommendations

1. Kolejność pracy: ticket w Planfile → `benefit plan` → skrypt, narzędzie albo GitEv → agent kodujący dla reszty.
2. Zacząć od trzech największych prac `batch`.
3. Przyjmować zmianę małego modelu dopiero po porównaniu zachowania na wielu danych.
