# Izsoļu monitors

Katru trešdienu ap 9:00 (Rīgas laikā) Claude ieplānotais uzdevums pārbauda:

| Avots | Kas tiek pārbaudīts |
|---|---|
| Possessor — izsoles | https://www.possessor.gov.lv/lv/auctions — katrs jauns izsoles objekts |
| Possessor — jaunumi | https://www.possessor.gov.lv/jaunumi — tikai raksti, kuros minēta izsole / pārdošana / atsavināšana / noma / nekustamais īpašums u.tml. |
| Possessor — paziņojumi | https://www.possessor.gov.lv/darbibas-jomas/zemesgabali-un-nekustama-ipasuma-objekti/pazinojumi — jauni paziņojumi (privatizācija, atsavināšana, noma) un to dokumenti |
| LVĢMC Vides centrs — izsoles | https://videscentrs.lvgmc.lv/lapas/izsoles — nekustamā un kustamā manta, gan pārdošana, gan noma (jauni sludinājumi un dokumenti) |
| Rīgas, Cēsu, Jūrmalas, Tukuma, Ropažu pašvaldības — e-izsoļu portāls | https://izsoles.ta.gov.lv — aktīvās izsoles, kuru rīkotājs ir pašvaldība, katrai no 5 teritorijām |
| Rīga — Īpašuma departaments | https://id.riga.lv — izsludinātās un plānotās pārdošanas izsoles, nomas izsoles |
| Cēsu novads | https://www.cesis.lv/lv/pasvaldiba/informacija/izsoles/ |
| Jūrmala | https://www.jurmala.lv/lv/izsoles |
| Tukuma novads | https://www.tukums.lv/lv/jaunumi?category[310]=310 (izsoles) |
| Ropažu novads | https://www.ropazi.lv/lv/izsolu-katalogs un "Nodod atsavināšanai" |
| LVĢMC Vides centrs — jaunumi | https://videscentrs.lvgmc.lv/jaunumi — tikai ar tiem pašiem atslēgvārdiem |

Pēc pārbaudes uz e-pastu tiek nosūtīts kopsavilkums: jaunie ieraksti (ar saitēm), Possessor aktuālās izsoles un brīdinājumi, ja kādu lapu neizdevās nolasīt.
E-pasta saturs: `email.html` un `email_subject.txt` (izveido `monitor.py`).

- Jau redzētie ieraksti: `state.json` (atjauno automātiski; ja izdzēš kādu avotu no faila, nākamā palaišana to tikai iegaumē bez paziņojuma).
- Atslēgvārdi jaunumiem: `NEWS_KEYWORDS` failā `monitor.py`.
- Lokāli: `pip install -r requirements.txt && python monitor.py`
