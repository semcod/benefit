---
{
  "schema": "wellmanifest.docs/document/v1",
  "id": "fleet-benefit",
  "kind": "analysis",
  "version": 1,
  "title": "Które prace najbardziej pomagają innym bibliotekom",
  "status": "draft",
  "owner": "semcod/benefit",
  "scope": "repository",
  "created": "2026-12-22",
  "updated": "2026-12-22",
  "review_after": "2027-03-22",
  "source_revision": "282f24a0ad9419ae9a7db71cbc43c6a734b6816f",
  "affected_repositories": ["semcod/benefit", "semcod/planfile", "subactor/subllm", "uritime/urtlog", "dockuri/urirun"],
  "evidence": ["https://github.com/semcod/benefit#how-the-benefit-is-calculated", "https://github.com/semcod/planfile/issues/550"]
}
---

# Analiza: Które prace najbardziej pomagają innym bibliotekom

<!-- docs:section question -->
## Question

Które projekty i otwarte zadania dają największą korzyść innym bibliotekom i jak to policzyć?

<!-- docs:section scope -->
## Scope

1404 projekty z lokalnego indeksu semcod search z 2026-12-22 oraz ich tickety Planfile.
Dokument wymienia tylko repozytoria publiczne. Projekty prywatne wchodzą do obliczeń, ale nie są tu nazwane.

<!-- docs:section method -->
## Method

Wzór i wagi opisuje [README](../../README.md#how-the-benefit-is-calculated). W skrócie: zasięg projektu to suma siły
połączeń ze wszystkimi bezpośrednimi i pośrednimi odbiorcami. Wynik zadania to wynik projektu razy priorytet, stan
i świeżość, podzielony przez rozmiar.

<!-- docs:section evidence -->
## Evidence

| Projekt | Wynik | Odbiorcy bezpośredni | Pośredni | Stabilność |
|---|--:|--:|--:|--:|
| dockuri/urirun | 100,0 | 111 | 106 | 100% |
| subactor/subllm | 93,6 | 50 | 232 | 100% |
| uritime/urtlog | 86,4 | 42 | 253 | 100% |
| dockuri/urirun-connectors-toolkit | 86,0 | 29 | 188 | 100% |
| dockuri/urirun-llm-runtime | 84,0 | 47 | 171 | 100% |
| semcod/planfile | 82,8 | 35 | 224 | 100% |
| if-uri/urirun-runtime | 82,4 | 6 | 211 | 75% |
| wellmanifest/wellman | 69,4 | 18 | 199 | 94% |
| semcod/apifit | 69,5 | 21 | 222 | 81% |
| semcod/nfo | 67,7 | 16 | 230 | 81% |

Zadania z najwyższym wynikiem, które mają publiczne issue otwarte w dniu analizy:

| Wynik | Issue | Priorytet | Zadanie |
|--:|---|---|---|
| 310 | [planfile#550](https://github.com/semcod/planfile/issues/550) | critical | Diagnoza i odzyskanie indeksu kolejki |
| 233 | [planfile#539](https://github.com/semcod/planfile/issues/539) | high | Obsługa zmiany nazw organizacji GitHub w synchronizacji |
| 233 | [planfile#555](https://github.com/semcod/planfile/issues/555) | high | Uzgodnienie stanu issue w podłączonych repozytoriach |
| 232 | [planfile#537](https://github.com/semcod/planfile/issues/537) | high | Samonaprawa porzuconych blokad magazynu i indeksu |
| 207 | [planfile#549](https://github.com/semcod/planfile/issues/549) | critical | Stabilna kolejka podczas przebudowy indeksu |
| 165 | [planfile#634](https://github.com/semcod/planfile/issues/634) | high | Wspólny backlog powiązany zależnościami |
| 165 | [planfile#635](https://github.com/semcod/planfile/issues/635) | high | Blokady SQLite i HTTP 503 przy odczycie ticketów |
| 165 | [urtlog#190](https://github.com/uritime/urtlog/issues/190) | normal | Nowe moduły publiczne nie przechodzą weryfikacji |
| 163 | [urtlog#199](https://github.com/uritime/urtlog/issues/199) | normal | Łańcuch zapisów nie przechodzi weryfikacji od pozycji 1 |

<!-- docs:section facts -->
## Facts

- 255 z 1404 projektów ma co najmniej jednego odbiorcę. Łączy je 1091 bezpośrednich połączeń.
- Z 10 917 niezakończonych ticketów po sklejeniu powtórzeń zostaje 3526. 8172 tickety wpisały skanery.
- Sześć pierwszych projektów zostaje w pierwszej dwudziestce przy wszystkich 16 zestawach wag.
- Issue 403, 537, 540, 549, 550, 558 i 635 w semcod/planfile dotyczą jednego obszaru: przebudowy i blokad indeksu.

<!-- docs:section hypotheses -->
## Hypotheses

- Te siedem issue może mieć wspólną przyczynę. Wskazują na to tytuły; kodu nie sprawdzono.
- Projekty semcod/planfile-io, semcod/bottlenecks i semcod/metrun mogą pomóc w pomiarze i przyspieszeniu indeksu.
  Wskazują na to ich opisy; działania nie sprawdzono.

<!-- docs:section limitations -->
## Limitations

- Wagi są oceną, a nie pomiarem. Kolumna stabilności pokazuje, jak bardzo wynik projektu od nich zależy.
- Użycie przez wiersz poleceń, HTTP lub kontener nie jest widoczne, więc narzędzia takie jak semcod/goal mają za niski wynik.
- Importy są czytane tylko z Pythona.
- Priorytety pochodzą z ticketów i nie były sprawdzane.

<!-- docs:section recommendations -->
## Recommendations

1. Zacząć od indeksu Planfile: najpierw diagnoza w issue 550, potem 537, 549 i 635 jako jedna praca.
2. Zmiany w sześciu pierwszych projektach testować razem z ich odbiorcami. Listę podaje `benefit why`.
3. Ograniczyć skanery, które wpisują ten sam ticket wielokrotnie, bo zasłaniają prawdziwe zadania.
