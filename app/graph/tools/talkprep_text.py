"""Every line the talk-preparation tools say to a person, in Kreyòl and English.

The flows carry these replies to WhatsApp as they are, so they follow the conversational
standard: plain words, no commands to type, no identifiers, next steps named the way the
menu names them. The language comes from the request (``lang``: hat/ht, eng/en, fra/fr),
else ``TALKPREP_LANG``, else Kreyòl, the personal line's language.
"""

import os

_ALIASES = {"ht": "ht", "hat": "ht", "cr": "ht", "en": "en", "eng": "en", "fr": "en", "fra": "en"}

# Publication codes as a person knows them, and the store's language ids as names.
PUBLICATIONS = {
    "ht": {"s34": "Plan diskou piblik (S-34)", "lmd": "Renmen moun, fè disip (lmd)",
           "th": "Bwochi ansèyman (th)", "scl": "Scl"},
    "en": {"s34": "Public talk outlines (S-34)", "lmd": "Love People, Make Disciples (lmd)",
           "th": "Teaching brochure (th)", "scl": "Scl"},
}
LANGUAGE_IDS = {
    "ht": {"0": "Angle", "1": "Panyòl", "3": "Franse", "51": "Kreyòl"},
    "en": {"0": "English", "1": "Spanish", "3": "French", "51": "Kreyòl"},
}
# A deck's language (the code the decks are tagged with) inside a sentence: Kreyòl writes the
# names of languages in small letters.
DECK_LANGUAGES = {
    "ht": {"ht": "kreyòl", "en": "angle", "fr": "franse", "es": "panyòl"},
    "en": {"ht": "Kreyòl", "en": "English", "fr": "French", "es": "Spanish"},
}

T = {
    "ht": {
        "error": "⚠️ Sa pa t mache. Eseye ankò pita.",
        # gates
        "gate_talk_missing": "Pa gen diskou sa a. Gade *Diskou mwen yo*, oswa *Ajoute yon diskou*.",
        "gate_revision_missing": "Pa gen vèsyon « {name} ». Kreye yon vèsyon anvan (Travay sou diskou › Kreye vèsyon).",
        "gate_no_draft": "Ou poko ekri okenn seksyon pou « {name} ». Ekri bouyon w nan SiYuan anvan, apre sa mande yon defi sou seksyon an. Evalyasyon an jije pwòp mo w yo.",
        "gate_no_eval": "Poko gen evalyasyon pou « {name} ». Fè evalyasyon an anvan (Travay sou diskou › Evalye diskou).",
        "gate_no_rehearsal": "Fè omwen yon repetisyon anvan w ekspòte (Travay sou diskou › Repetisyon).",
        # help
        "help": (
            "🎙️ *Preparasyon diskou*\n"
            "Ou toujou pale de yon diskou ak nimewo l, jan l ye sou plan an.\n\n"
            "*1. Kòmanse.* Prepare diskou a pou dimanch li (prepare diskou 75 pou 2026-12-27), oswa chwazi youn ki la deja.\n"
            "*2. Di mesaj santral ou.* Nan yon sèl fraz, ak mo pa w, sa diskou a ye (fil wouj la). Tout rès la depann de li. Apre sa chwazi youn oswa de leson pou w travay (leson 8 12).\n"
            "*3. Ekri nòt pa w.* Nan SiYuan, pou chak pati: premye minit la, fraz kle yo ak dènye minit la an antye; twa mo pa liy pou rès la. Nòt, pa yon diskou ekri mo pou mo.\n"
            "*4. Mande yon defi.* Antrenè a poze kesyon sou mo pa w yo; li pa janm ekri pou ou. Reponn alekri, korije, mande ankò.\n"
            "*5. Evalye.* M li bouyon w sou 20 leson bwochi ansèyman an, chak leson ak yon fraz ki soti nan tèks pa w, epi m di w sa pou w travay. Pa gen nòt.\n"
            "*6. Repete.* Pale sou nòt ou yo epi voye yon nòt vokal: m mezire tan an ak poz yo. Apre yon repetisyon tout diskou a, reponn de kesyon, wi oswa non.\n"
            "*7. Ekspòte.* Rasanble maniskri w lè gen yon vrè repetisyon.\n"
            "*8. Jou apre a.* Bilan: sa k te mache, sa k pa t mache, ak yon sèl bagay ou pral fè yon lòt jan, k ap tounen lè w ap prepare pwochen diskou w; make yon leson metrize lè w posede l; gade pwogrè w.\n\n"
            "Gid konplè: SiYuan › Life › Gid — Preparasyon Diskou."
        ),
        # status
        "no_talks": "🎙️ *Poko gen diskou.*\nAjoute youn ak nimewo plan li (Ajoute yon diskou), oswa gade piblikasyon yo.",
        "status_title": "🎙️ *Diskou ou yo*",
        "active_line": "🎙️ Diskou {handle} — {title}",
        "status_talk": "\n*Diskou {handle}* — {title}{active}",
        "active_mark": " · aktif",
        "status_no_revision": "   poko gen vèsyon",
        "status_rev": "   • {name}: {thread}, {prog}",
        "thread_set": "fil wouj la la",
        "thread_missing": "pa gen fil wouj",
        "prog_sections": "{total} seksyon",
        "prog_drafted": "{drafted}/{total} seksyon ekri",
        "status_next": "\nPou travay sou youn: Chwazi yon diskou (egzanp {handle}).",
        # select
        "select_which": "Ki diskou? Di m nimewo a, jan l ye sou plan an (egzanp 50). Gade *Diskou mwen yo* pou lis la.",
        "select_unknown": "Mwen pa gen diskou « {query} ». Gade *Diskou mwen yo*, oswa *Ajoute yon diskou*.",
        "select_ok": "✅ N ap travay sou *diskou {handle}* — {title}",
        "select_revisions": "Vèsyon yo:",
        "select_rev_line": "   • {name}{thread}",
        "select_thread_mark": " · fil wouj la la",
        "select_no_revisions": "Poko gen vèsyon.",
        "select_next_with_revs": "Apre sa: travay sou yon seksyon, oswa kreye yon lòt vèsyon pou yon lòt oditwa.",
        "select_next_no_revs": "Apre sa: kreye yon vèsyon pou oditwa a (Travay sou diskou › Kreye vèsyon).",
        "disambiguation": "🤔 Plizyè diskou koresponn ak « {query} ». Kilès? Reponn ak nimewo a.",
        "disambiguation_line": "• {selector}: {title}",
        # publications and topics
        "pubs_none": "Pa gen piblikasyon sou bwat la.",
        "pubs_title": "📚 *Piblikasyon ki disponib*",
        "pub_line": "• {name} — {langs} — {topics} sijè",
        "topics_need_pub": "Di m ki piblikasyon (egzanp S-34).",
        "topics_none": "Pa jwenn sijè pou « {pub} ».",
        "topics_title": "📋 *Sijè nan {pub}*",
        "topic_line": "• {name} — {category}",
        "topics_more": "\n_(premye 30 sou {n})_",
        "topics_next": "\n\nPou ajoute youn: Ajoute yon diskou, ak nimewo l.",
        # import
        "import_no_pub": "Pa gen piblikasyon aktif. Gade sijè yon piblikasyon anvan, oswa voye fichye .jwpub la.",
        "import_ok": "✅ *Diskou {handle} ajoute* — {title}\n{sections} seksyon, {points} pwen.\nSe li ki aktif kounye a. Apre sa: kreye yon vèsyon pou oditwa a.",
        # revision
        "rev_which_talk": "📌 Pou ki diskou? Chwazi l anvan (Chwazi yon diskou, ak nimewo a).",
        "rev_exists": "Vèsyon « {name} » egziste deja pou diskou sa a. Chwazi yon lòt non, egzanp v2.",
        "rev_canvases_ready": "\nEspas travay ou yo pare nan SiYuan: {url}\nEkri bouyon w nan chak seksyon anvan.",
        "rev_canvases_deferred": "\n⚠️ SiYuan pa reponn, okenn espas poko kreye. N ap eseye ankò pwochen fwa ou voye yon bouyon. Vèsyon an anrejistre kanmenm.",
        "rev_created": "✅ *Vèsyon « {name} » kreye* pou diskou {handle} — {title}\nOditwa: {audience}{note}\nApre sa:\n1. Di mesaj santral ou nan yon fraz (fil wouj la).\n2. Ekri bouyon w nan chak seksyon, apre sa mande yon defi.",
        "rev_not_found": "Pa jwenn vèsyon « {name} ».",
        "no_active_revision": "⚠️ Pa gen vèsyon aktif. Kreye youn anvan (Travay sou diskou › Kreye vèsyon).",
        # coaching
        "challenge": "🥊 *Defi pou « {section} »*\n\n{report}\n\n_Reponn kesyon yo nan SiYuan, fè defi awotvwa yo, korije bouyon w, apre sa mande yon lòt defi._",
        "develop_ok": "✅ *Bouyon referans pou « {section} »*\n\n_{preview}_\n\n_Konpare l ak bouyon pa w: kisa l fè ou pa t fè? Pa janm bay li jan l ye a._",
        "develop_failed": "⚠️ Mwen pa t ka fè referans pou « {section} ». Verifye non seksyon an.",
        "thread_ask": "⚠️ Di m mesaj santral ou nan YON fraz, ak mo pa w.",
        "thread_done": "🧵 *Fil wouj la fikse pou « {name} »*\n_{thread}_\n\nChak defi ap konpare bouyon w ak li. Ou ka di l pa kè, mo pou mo?",
        # evaluation
        "eval_no_drafts": "✍️ Poko gen bouyon pa w nan SiYuan. Ekri seksyon yo anvan: m evalye mo pa w, pa mo pa m.",
        "eval_title": "📝 *Evalyasyon bouyon w (« {name} »)*",
        "eval_missing": "⚠️ Poko ekri (pa evalye): {missing}",
        "eval_focus": "🎯 Travay sou pwen sa yo anvan: {points}.",
        "eval_next": "\nPou sa l jwenn, leson pa leson, voye: nòt.",
        "scores_none": "Poko gen evalyasyon pou « {name} ». Fè evalyasyon an anvan.",
        "scores_title": "📊 *Sa evalyasyon an jwenn nan « {name} »*",
        "scores_point": "• {unit} {n}, {title}: {weak}",
        "scores_weak": "Lòt leson yo pa montre anyen pou travay.",
        "scores_focus": "🎯 De pwen pou w travay jiska pwochen evalyasyon an: {points}.",
        # rehearsal
        "rehearsal_title": "🎤 *Repetisyon #{n}: konsèy pou « {name} »*\n\n{cues}",
        "audio_ask": "🎤 Voye m yon nòt vokal repetisyon w (oswa lyen l), epi di m ki seksyon li ye.",
        "whole_talk": "tout diskou a",
        "audio_title": "🎤 *Repetisyon analize — {label}*",
        "audio_timing": "⏱ {m}:{s:02d} sou {target} min ({diff})",
        "timing_over": "{n} s an plis",
        "timing_under": "{n} s mwens",
        "timing_on": "egzak nan minit la",
        "audio_free": "⏱ {m}:{s:02d}",
        "audio_pauses": "⏸ {n} poz, pi long lan {longest:.1f} s",
        "audio_no_pauses": "💡 Pa gen poz ki depase 0,6 s: oditwa a bezwen silans pou kenbe pwen yo. Kote w ap mete yo?",
        "audio_long_gap": "💡 Yon twou {gap:.0f} s: yon poz ki vle di yon bagay, oswa fil la ki pèdi? Se ou ki konnen.",
        "audio_continuous": "💡 Ou pale prèske san rete; kite plas pou respire.",
        "audio_footer": "_Apre yon repetisyon tout diskou a, poze tèt ou de kesyon, wi oswa non: èske w te leve je w plis pase w te bese yo, e èske chak pati te kòmanse nan minit li?_",
        # export, cost, deck, notebook
        # the loop: prepare, focus, draft, answer, model, rate, debrief, mastery, progress
        "prepare_ask_date": "📅 Pou ki dimanch? Bay dat la (egzanp 2026-12-27).",
        "prepare_ok": "✅ *Diskou {handle} ap prepare* — {title}\nDimanch {date}, nan {days} jou. Vèsyon « {name} ».\nApre sa: di mesaj santral ou nan yon fraz (fil wouj la), epi chwazi youn oswa de leson pou w travay.",
        "prepare_one_thing": "📌 Apre dènye diskou w, ou te di w ap fè sa yon lòt jan: « {thing} ». Kopye l sou nouvo fèy diskou w la, anba « Before you start ».",
        "prepare_exists": "📌 Diskou {handle} pou {date} ap prepare deja (« {name} »); se li ki aktif kounye a.",
        "focus_ask": "🎯 Ki leson, youn oswa de? Di nimewo yo (1 a 20), egzanp 8 12, oswa 8-45 pou yon sou-pwen.",
        "section_ask": "🤔 Ki pati? Di nimewo l (egzanp 1), oswa yon mo nan tit li.",
        "focus_propose": "🎯 Dapre dènye bilan w, m ta pwopoze: {points}. Di nimewo ou chwazi yo.",
        "focus_bad": "⚠️ Di youn oswa de leson, 1 a 20 (egzanp 8 12). Yon sou-pwen dwe fè pati leson l (8-45).",
        "focus_set": "🎯 *Leson pou « {name} »:* {points}\n\nSa bwochi a di pou yo:\n{leads}\n\nChak defi ap gade yo anvan.",
        "draft_ask": "✍️ Di m ki pati, ak mo pou m ajoute yo.",
        "draft_ok": "✍️ Ajoute nan « {section} » ({words} mo). Pati ki ekri: {drafted}/{total}.",
        "answer_ask": "✍️ Ki kesyon, ak repons ou? Egzanp: repons 1, epi mo pa w yo.",
        "answer_none_open": "✅ Pa gen kesyon ki rete sou « {section} »; mande yon lòt defi.",
        "answer_which": "🤔 « {section} » gen {left} kesyon ki rete; di kilès, 1 a {left}.",
        "answer_ok": "✅ Repons lan sove. Rete {left} kesyon sou « {section} ».",
        "answer_ok_clear": "✅ Repons lan sove; pa gen kesyon ki rete sou « {section} ». Korije bouyon w, apre sa mande yon lòt defi, oswa tèks modèl la.",
        "model_ok": "🧪 *Tèks modèl pou « {section} »* nan jounal antrènman pati a, bò kote bouyon w. Li l fas ak pa w: kisa l fè ou pa t fè? Pa janm bay li jan l ye a.",
        "model_gate_draft": "✍️ Ekri bouyon pa w pou « {section} » anvan; tèks modèl la se pou konpare ak mo pa w.",
        "model_gate_challenge": "🥊 Mande yon defi sou « {section} » epi reponn li anvan; tèks modèl la vini apre yon defi ou fin reponn.",
        "model_gate_answers": "❓ Reponn kesyon ki rete sou « {section} » anvan; tèks modèl la ap tann repons ou yo.",
        "rate_ask": "🎤 Apre yon repetisyon tout diskou a, de kesyon, wi oswa non. Èske w te leve je w plis pase w te bese yo? Èske chak pati te kòmanse nan minit ki ekri anlè l la? Reponn: fin repete wi non.",
        "rate_ok": "✅ Sove: de wi. Repete l ankò menm jan an.",
        "run_no_look": "👀 Yon non pou je yo vle di nòt yo gen twòp mo, oswa gen yon fraz antye ou poko konnen. Redwi nòt yo a twa mo, epi di fraz la jiskaske li vini san papye a.",
        "run_no_time": "⏱ Yon non pou minit yo mande w deside kounye a, lakay ou, sa w ap koupe. Kwonometre chak repetisyon, epi ekri minit chak pati bò kote plan an.",
        "rate_unknown": "🤔 TalkPrep pa mande nimewo. Apre yon repetisyon tout diskou a, reponn de kesyon, wi oswa non: fin repete wi non.",
        "audio_rate": "_Apre yon repetisyon tout diskou a, de kesyon, wi oswa non: èske w te leve je w plis pase w te bese yo? Èske chak pati te kòmanse nan minit li? Reponn: fin repete wi non._",
        "debrief_no_date": "📅 Vèsyon sa a pa gen dimanch; bilan an vini apre diskou a fin bay.",
        "debrief_too_soon": "📅 Diskou a se {date}, nan {days} jou; bilan an vini jou apre a.",
        "debrief_ask": "📝 Twa repons, nan bwat « After the talk » sou fèy diskou w la: sa k te mache, sa k pa t mache, ak yon sèl bagay ou pral fè yon lòt jan pwochen fwa. Nan chat: bilan sa k te mache | sa k pa t mache | yon sèl bagay la.",
        "debrief_ok": "📝 *Bilan sove pou « {name} ».* Diskou a make kòm bay.",
        "debrief_next": "Jodi a, anrejistre ankò minit ki te pi mal la. Lè w ap prepare pwochen diskou w, TalkPrep ap montre w yon sèl bagay sa a anvan. Make yon leson metrize lè w fin posede l (metrize 8).",
        "mastered_ask": "🏁 Ki leson, 1 a 20? Egzanp: metrize 8.",
        "mastered_needs_debrief": "🏁 Metrize vini apre bilan diskou a; bay twa repons yo anvan.",
        "mastered_ok": "🏁 Make kòm metrize: {point}. Konsèy kongregasyon an ap di rès la.",
        "progress_none": "📈 Poko gen anyen. Pwogrè a kòmanse ak yon leson ou chwazi, yon evalyasyon oswa yon nòt repetisyon.",
        "progress_title": "📈 *Pwogrè w, leson pa leson*",
        "progress_focused": "chwazi {n} fwa",
        "progress_mastered": "metrize {date}",
        "export_ok": "✅ *Maniskri a rasanble pou « {name} »*\nGade l nan SiYuan: {url}\n\nApre sa: kat memwa (Zouti etid › Kat Anki), oswa nòt nan SiYuan.",
        "export_failed": "⚠️ Mwen pa t ka rasanble maniskri « {name} ».",
        "cost": "💰 *Depans AI sesyon sa a*\nMo ki antre: {prompt:,}\nMo ki soti: {completion:,}\nTotal: {total:,}\nEstimasyon: ~${usd:.4f}",
        "deck_none": "⚠️ Pa jwenn kat pou « {what} ».",
        "siyuan_not_configured": "⚠️ SiYuan pa konfigire sou bwat la; nòt yo pa gen kote pou ale.",
        "siyuan_ok": "✅ *Voye nan SiYuan*\nKat: {n}\nGade: {url}",
        # ── Recordings and the deck (draft for the owner's reading: every Kreyòl line below) ──
        "rec_months": "jan fev mas avr me jen jiy out sep okt nov des",
        "rec_minutes": "sou {m} min",
        "rec_minutes_invented": "sou {m} min, yon chif pa defo, pa soti nan plan an",
        "rec_talk_n": "diskou {talk}",
        "rec_part_n": "pati {part}",
        "rec_target_whole": "tout diskou a",
        "rec_target_first_minute": "premye minit lan",
        "rec_target_last_minute": "dènye minit lan",
        "rec_target_delivery": "jou prezantasyon an",
        "rec_slot_book": "liv la, {unit}, jou {day}",
        "rec_slot_book_unit": "liv la, {unit}",
        "rec_slot_anchor": "chak mwa, {month}",
        "rec_slot_inbox": "bwat la",
        "rec_take": "take {n}",
        "rec_day": "jou {day}",
        "rec_quoted": "« {label} »",
        "rec_part_title": "Pati {n}",
        "rec_part_row": "{n}. {title}",
        "rec_saved": "🎙️ Sove: {slot}, take {n}.",
        "rec_saved_again": "🎙️ Li te deja sove: {slot}, take {n}.",
        "rec_not_saved": "⚠️ Mwen pa t ka kenbe anrejistreman an. Eseye voye l ankò.",
        "rec_does_not_play": "⚠️ Fichye sa a pa jwe isit la; li kenbe jan l te rive.",
        "rec_does_not_play_short": "pa jwe",
        "rec_inbox_ask": "🎙️ Sove nan bwat la ({n} ap tann). Ki pati diskou {talk}? Reponn ak nimewo a.",
        "rec_inbox_ask_talk": "🎙️ Sove nan bwat la ({n} ap tann). Ki diskou, ki pati? Egzanp: diskou 75 pati 2.",
        "rec_placed": "🎙️ {n} mete nan {slot}: take {takes}.",
        "rec_nothing_waits": "📥 Pa gen anyen k ap tann nan bwat la.",
        "rec_part_not_found": "🤔 Pa gen pati {part} nan plan an. Pati yo:\n{parts}",
        "rec_talk_not_found": "🤔 Diskou sa a pa sou bwat la, e mwen pa jwenn plan li.",
        "rec_which_talk": "🤔 Ki diskou? Egzanp: diskou 75 pati 2.",
        "rec_which_part": "🤔 Ki pati? Egzanp: pati 2.",
        "rec_which_take": "🤔 Ki take? Egzanp: pati 2 take 3.",
        "rec_unit_unknown": "🤔 Mwen pa konnen chapit sa a nan liv la. Egzanp: liv 1 jou 1.",
        "rec_slot_unknown": "🤔 Mwen pa konprann ki kote pou m mete l.",
        "rec_sending": "🎧 M ap voye: {what}",
        "rec_send_off": "⚠️ Liy pou voye anrejistreman yo poko pare sou bwat la.",
        "rec_send_failed": "⚠️ Mwen pa t ka voye anrejistreman an. Li toujou sou bwat la; eseye ankò pita.",
        "rec_too_big": "⚠️ Fichye a twò gwo pou WhatsApp ({mb} Mo); li rete sou bwat la.",
        "rec_what_take": "{slot}, take {n}, {when}",
        "rec_what_pair": "{slot}: take {a}, apre sa take {b}",
        "rec_what_book_pair": "liv la, {unit}: premye jou a, apre sa dènye a",
        "rec_what_anchors": "chak mwa yo, youn apre lòt",
        "rec_what_original": "fichye orijinal la, {slot}, take {n}",
        "rec_whole_best": "tout diskou {talk}, pati pa pati, pi bon an (oswa dènye a) chak fwa: {dur}",
        "rec_whole_latest": "tout diskou {talk}, pati pa pati, dènye a chak fwa: {dur}",
        "rec_whole_missing": "Sa k manke: pati {parts}.",
        "rec_whole_none": "🎙️ Poko gen yon pati diskou {talk} ki anrejistre.",
        "rec_compare_need_two": "🎙️ {slot}: fòk gen omwen de take pou konpare.",
        "rec_book_pair_none": "📖 Liv la, {unit}: fòk gen premye jou a ak yon lòt jou anvan.",
        "rec_none": "🎙️ Poko gen anrejistreman. Voye yon nòt vokal pou kòmanse.",
        "rec_none_here": "🎙️ Pa gen anrejistreman pou {slot}.",
        "rec_no_take_n": "🎙️ Pa gen take {n} nan {slot}.",
        "rec_list_title": "🎙️ *Rekòdman yo*",
        "rec_list_title_part": "🎙️ *{slot}*",
        "rec_list_title_book": "📖 *Liv la, {unit}*",
        "rec_list_part": "• {what}: {count} anrejistre, dènye a {when}{best}",
        "rec_list_best": "pi bon an: take {n}",
        "rec_list_inbox": "📥 Bwat la: {count} ap tann yon pati.",
        "rec_list_book": "📖 Liv la: {units}",
        "rec_list_anchors": "🗓 Chak mwa: {months}",
        "rec_list_hint": "Pou w koute youn, reponn ak nimewo pati a (oswa, egzanp: pati 2 take 3).",
        "rec_inbox_title": "📥 *Bwat la*, sa k ap tann yon pati",
        "rec_inbox_empty": "📥 Bwat la vid.",
        "rec_anchors_title": "🗓 *Chak mwa*",
        "rec_anchors_none": "🗓 Poko gen anrejistreman chak mwa.",
        "rec_before_ok": "🏷 Anrejistreman k ap vini yo ale nan {slot}, pou {minutes} minit oswa jiskaske w nonmen yon lòt.",
        "rec_active_talk": "🎙️ Anrejistreman k ap vini yo ale nan diskou {talk}. Di ki pati: pati 2.",
        "rec_active_part": "🎙️ Anrejistreman k ap vini yo ale nan diskou {talk}, pati {part}, jiskaske w chanje l.",
        "rec_best_ok": "⭐ {slot}, take {n}: se pi bon an kounye a.",
        "rec_label_ok": "🏷 {slot}, take {n}: « {label} ».",
        "rec_label_cleared": "🏷 {slot}, take {n}: pa gen non ankò.",
        "rec_delete_ok": "🗑 Efase: {slot}, take {n}. Fichye a rete; ou ka remèt li.",
        "rec_restore_ok": "↩️ Remèt: {slot}, take {n}.",
        "rec_restore_already": "↩️ {slot}, take {n} pa t efase.",
        "rec_move_ok": "➡️ {slot}, take {n} se kounye a {dest}, take {m}.",
        "rec_also_ok": "➕ {slot}, take {n} konte tou pou {dest}, take {m}.",
        "rec_also_already": "✅ {slot}, take {n} deja konte pou {dest}, take {m}.",
        "rec_also_inbox": "🤔 Rekòdman sa a nan bwat la toujou: deplase l nan yon pati anvan.",
        "rec_not_yours": "🔒 Rekòdman yo se pou mèt liy lan sèlman.",
        "rec_no_media": "🎙️ Pa gen son ni videyo nan mesaj sa a.",
        "rec_sweep_found": "🎙️ {n} anrejistreman ki pa t rive te sove nan bwat la. Ki pati? Reponn ak nimewo a.",
        "rec_help": (
            "🎙️ *Rekòdman*\n"
            "Voye yon nòt vokal: li sove pou pati w ap travay la, oswa nan bwat la.\n"
            "• pou pati 2: sa k ap vini yo ale nan pati 2\n"
            "• diskou 75 pati 2: diskou ak pati aktif yo\n"
            "• rekòdman: lis la · rekòdman pati 2\n"
            "• koute pati 2 (dènye, premye, pi bon, take 3)\n"
            "• konpare pati 2 (take 1 ak 4)\n"
            "• tout diskou a (pi bon, dènye)\n"
            "• pi bon pati 2 take 3 · non pati 2 take 3: dousman\n"
            "• deplase pati 2 take 3 nan pati 4 · efase pati 2 take 3 · remèt pati 2 take 3\n"
            "• ajoute liv 1 jou 1 take 1 nan chak mwa: menm rekòdman an konte de fwa\n"
            "• liv 1 jou 1 · liv 1 konpare · chak mwa · chak mwa koute\n"
            "• orijinal pati 2 take 3"
        ),
        "deck_activating": "🧠 Kat diskou {talk} yo ap limen nan Anki; y ap parèt apre telefòn ou senkronize.",
        "deck_no_tool": "⚠️ Kat yo pa ka limen: zouti Anki a oswa kle li yo pa sou bwat la.",
        "deck_which_talk": "🤔 Ki diskou? Chwazi yon diskou anvan (Chwazi yon diskou); apre sa kat li yo ap limen.",
        "deck_in_anki": "🧠 Kat {what} yo nan Anki sou bwat la; pa gen fichye pou telechaje. Senkronize Anki sou telefòn ou.",
        "deck_not_s34": "🤔 Diskou sa a pa soti nan plan diskou piblik yo (S-34): li pa gen kat nan Anki.",
        # ── The decks by study point, the outdated outline, the wake (drafts for the owner's reading) ──
        "focus_deck": "🧠 Nan Anki, kat leson sa yo ap vin anvan: kat bwochi a, etid liv lekòl la ak ka pratik yo. Y ap parèt apre telefòn ou senkronize.",
        "focus_deck_no_tool": "⚠️ Kat leson sa yo pa ka vin anvan nan Anki: zouti Anki a oswa kle li yo pa sou bwat la.",
        "deck_outdated": "⚠️ Diskou {talk}: gen yon plan an {twin} ki pi resan pase plan an {lang}. Pati yo oswa minit yo ka diferan, e chak kat montre dat plan li. Kat diskou sa a an {twin} nan Anki tou.",
        "deck_outdated_alone": "⚠️ Diskou {talk}: pati plan an {lang} yo pa bay menm kantite minit ak diskou a, kidonk plan an ka pa ajou. Chak kat montre dat plan li.",
        "deck_outdated_subject": "Diskou {talk}: yon plan ki pi ansyen",
        "deck_woke_subject": "Nouvo kat nan Anki",
        "deck_woke_both": "🧠 Ou konn 20 leson bwochi a pa nimewo yo kounye a, kidonk etid liv lekòl la ({be}) ak ka pratik yo an angle ({cases}) leve nan Anki; senkronize Anki sou telefòn ou pou w wè yo.",
        "deck_woke_be": "🧠 Ou konn 20 leson bwochi a pa nimewo yo kounye a, kidonk etid liv lekòl la leve nan Anki ({be}); senkronize Anki sou telefòn ou pou w wè yo.",
        "deck_woke_cases": "🧠 Ou konn 20 leson bwochi a pa nimewo yo kounye a, kidonk ka pratik yo an angle leve nan Anki ({cases}); senkronize Anki sou telefòn ou pou w wè yo.",
        "deck_woke_cases2": "🧠 Ou byen konnen premye ka pratik yo kounye a, kidonk yon dezyèm seri ak lòt sèn leve nan Anki ({cases}); senkronize Anki sou telefòn ou pou w wè yo.",
        "audio_undecodable": "⚠️ Fichye son sa a pa jwe; mwen pa ka mezire l.",
    },
    "en": {
        "error": "⚠️ That did not work. Try again later.",
        "gate_talk_missing": "I do not have that talk yet. See *My Talks*, or *Add a talk*.",
        "gate_revision_missing": "There is no version called “{name}”. Create one first (Work on talk › Create version).",
        "gate_no_draft": "You have not drafted any part of “{name}” yet. Write your draft in SiYuan first, then ask for a challenge on it. Evaluation judges your own words.",
        "gate_no_eval": "No evaluation yet for “{name}”. Evaluate first (Work on talk › Evaluate talk).",
        "gate_no_rehearsal": "Rehearse at least once before exporting (Work on talk › Rehearsal).",
        "help": (
            "🎙️ *Talk preparation*\n"
            "You always name a talk by its number, as it is on the outline.\n\n"
            "*1. Start.* Prepare the talk for its Sunday (prepare talk 75 for 2026-12-27), or choose one already there.\n"
            "*2. Say your central message.* In one sentence, in your words, what the talk is about (the thread). Everything else rests on it. Then choose one or two study points to work on (set focus 8 12).\n"
            "*3. Write your own notes.* In SiYuan, write your first minute, each part's key sentences and your last minute in full; three words a line for the rest. Notes, never a script.\n"
            "*4. Ask for a challenge.* I question your words; I never write them for you. Answer in writing, revise, ask again.\n"
            "*5. Evaluate.* I read your draft against the teaching brochure's twenty study points, quote a line of yours for each, and say what to work on. No score.\n"
            "*6. Rehearse.* Speak from your notes and send a voice note: I measure the time and the pauses. After a full run (the whole talk, aloud, start to finish), answer two questions, yes or no.\n"
            "*7. Export.* After your first rehearsal aloud, assemble your manuscript.\n"
            "*8. The day after.* The debrief: what worked, what did not, and the one thing you will do differently. That one thing comes back when you prepare your next talk. Mark a point mastered once you own it, and look at your progress.\n\n"
            "Full guide: SiYuan › Life › Gid — Preparasyon Diskou."
        ),
        "no_talks": "🎙️ *No talks yet.*\nAdd one by its outline number (Add a talk), or look at the publications.",
        "status_title": "🎙️ *Your talks*",
        "active_line": "🎙️ Talk {handle} — {title}",
        "status_talk": "\n*Talk {handle}* — {title}{active}",
        "active_mark": " · active",
        "status_no_revision": "   no version yet",
        "status_rev": "   • {name}: {thread}, {prog}",
        "thread_set": "thread set",
        "thread_missing": "no thread yet",
        "prog_sections": "{total} part(s)",
        "prog_drafted": "{drafted}/{total} parts drafted",
        "status_next": "\nTo work on one: Choose a talk (e.g. {handle}).",
        "select_which": "Which talk? Tell me the number as it is on the outline (e.g. 50). See *My Talks* for the list.",
        "select_unknown": "I have no talk “{query}”. See *My Talks*, or *Add a talk*.",
        "select_ok": "✅ Working on *talk {handle}* — {title}",
        "select_revisions": "Versions:",
        "select_rev_line": "   • {name}{thread}",
        "select_thread_mark": " · thread set",
        "select_no_revisions": "No versions yet.",
        "select_next_with_revs": "Next: work on a part, or create another version for another audience.",
        "select_next_no_revs": "Next: create a version for the audience (Work on talk › Create version).",
        "disambiguation": "🤔 More than one talk matches “{query}”. Which one? Reply with the number.",
        "disambiguation_line": "• {selector}: {title}",
        "pubs_none": "No publications here yet.",
        "pubs_title": "📚 *Publications available*",
        "pub_line": "• {name} — {langs} — {topics} topics",
        "topics_need_pub": "Tell me which publication (e.g. S-34).",
        "topics_none": "No topics found for “{pub}”.",
        "topics_title": "📋 *Topics in {pub}*",
        "topic_line": "• {name} — {category}",
        "topics_more": "\n_(first 30 of {n})_",
        "topics_next": "\n\nTo add one: Add a talk, with its number.",
        "import_no_pub": "I do not know which publication that talk is from. Look at a publication's topics first, or send its .jwpub file.",
        "import_ok": "✅ *Talk {handle} added* — {title}\n{sections} part(s), {points} points.\nIt is now your active talk. Next: create a version for the audience.",
        "rev_which_talk": "📌 For which talk? Choose it first (Choose a talk, by its number).",
        "rev_exists": "Version “{name}” already exists for this talk. Pick another name, e.g. v2.",
        "rev_canvases_ready": "\nYour pages are ready in SiYuan: {url}",
        "rev_canvases_deferred": "\n⚠️ SiYuan did not answer, so no page is made yet. I will try again the next time you send a draft. The version is saved anyway.",
        "rev_created": "✅ *Version “{name}” created* for talk {handle} — {title}\nAudience: {audience}{note}\nNext:\n1. Say your central message in one sentence (the thread).\n2. Write your draft of each part, then ask for a challenge.",
        "rev_not_found": "Version “{name}” not found.",
        "no_active_revision": "⚠️ No active version. Create one first (Work on talk › Create version).",
        "challenge": "🥊 *Challenge for “{section}”*\n\n{report}\n\n_Answer the questions in SiYuan, do the out-loud challenges, revise your draft, then ask for another challenge._",
        "develop_ok": "✅ *Model text for “{section}”*\n\n_{preview}_\n\n_Study it against your draft: what did it do that you did not? Never deliver it as it is._",
        "develop_failed": "⚠️ I could not make the model text for “{section}”. Check the part's name.",
        "thread_ask": "⚠️ Tell me your central message in *one* sentence, in your words.",
        "thread_done": "🧵 *Thread set for “{name}”*\n_{thread}_\n\nEvery challenge will now compare your draft with it. Can you say it from memory, word for word?",
        "eval_no_drafts": "✍️ No draft of yours in SiYuan yet. Write the parts first: I evaluate your words, not mine.",
        "eval_title": "📝 *Evaluation of your draft (“{name}”)*",
        "eval_missing": "⚠️ Not drafted yet (not evaluated): {missing}",
        "eval_focus": "🎯 Work on these points first: {points}.",
        "eval_next": "\nTo see what it found under each study point, send: scores.",
        "scores_none": "Nothing evaluated yet for “{name}”. Evaluate first.",
        "scores_title": "📊 *What the evaluation found in “{name}”*",
        "scores_point": "• {unit} {n}, {title}: {weak}",
        "scores_weak": "The other study points show nothing to work on.",
        "scores_focus": "🎯 Two to work on until the next evaluation: {points}.",
        "rehearsal_title": "🎤 *Rehearsal #{n}: cues for “{name}”*\n\n{cues}",
        "audio_ask": "🎤 Send me a voice note of your rehearsal (or its link), and tell me which part it is.",
        "whole_talk": "whole talk",
        "audio_title": "🎤 *Rehearsal analysed — {label}*",
        "audio_timing": "⏱ {m}:{s:02d} against {target} min ({diff})",
        "timing_over": "{n} s over",
        "timing_under": "{n} s under",
        "timing_on": "on the minute",
        "audio_free": "⏱ {m}:{s:02d}",
        "audio_pauses": "⏸ {n} pause(s), longest {longest:.1f} s",
        "audio_no_pauses": "💡 No pause over 0.6 s: the audience needs silence to keep the points. Where will you put your pauses?",
        "audio_long_gap": "💡 A {gap:.0f} s gap: a pause that means something, or a moment you lost your place? Only you know.",
        "audio_continuous": "💡 Near-continuous speech; leave room to breathe.",
        "audio_footer": "_After a full run, ask yourself two questions, yes or no: did you look up more than you looked down, and did each part start at the minute written at its top?_",
        # the loop: prepare, focus, draft, answer, model, rate, debrief, mastery, progress
        "prepare_ask_date": "📅 For which Sunday? Give the date (e.g. 2026-12-27).",
        "prepare_ok": "✅ *Talk {handle} is being prepared* — {title}\nSunday {date}, in {days} days. Version “{name}”.\nNext: say your central message in one sentence (the thread), then choose one or two study points to work on.",
        "prepare_one_thing": "📌 After your last talk you said you would do this differently: “{thing}”. Copy it onto your new talk sheet, under “Before you start”.",
        "prepare_exists": "📌 Talk {handle} for {date} is already being prepared (“{name}”); it is your active talk now.",
        "focus_ask": "🎯 Which study points, one or two? Say their numbers (1 to 20), e.g. 8 12, or 8-45 for one item inside point 8.",
        "section_ask": "🤔 Which part? Say its number (e.g. 1), or a word of its title.",
        "focus_propose": "🎯 From your last debrief, I would propose: {points}. Say the numbers you choose.",
        "focus_bad": "⚠️ Name one or two study points, 1 to 20 (e.g. 8 12). The number after the dash must be an item of that point (8-45).",
        "focus_set": "🎯 *Focus for “{name}”:* {points}\n\nThe brochure's own tips for them:\n{leads}\n\nEvery challenge weighs these first.",
        "draft_ask": "✍️ Tell me the part, and the words to add.",
        "draft_ok": "✍️ Added to “{section}” ({words} words). Parts drafted: {drafted}/{total}.",
        "answer_ask": "✍️ Which question, and your answer? E.g. answer 1, then your words.",
        "answer_none_open": "✅ No open question on “{section}”; ask for the next challenge.",
        "answer_which": "🤔 “{section}” has {left} open question(s); say which one, 1 to {left}.",
        "answer_ok": "✅ Answered. {left} open question(s) left on “{section}”.",
        "answer_ok_clear": "✅ Answered; nothing left open on “{section}”. Revise your draft, then ask for another challenge, or for a model text to compare with yours.",
        "model_ok": "🧪 *Model text for “{section}”* is in SiYuan, in the part's coaching log beside your draft. Read it against yours: what did it do that you did not? Never deliver it.",
        "model_gate_draft": "✍️ Write your own draft of “{section}” first; the model text is there to compare with yours.",
        "model_gate_challenge": "🥊 Ask for a challenge on “{section}” and answer it first; then ask for the model text.",
        "model_gate_answers": "❓ Answer the open questions on “{section}” first; the model text waits for your answers.",
        "rate_ask": "🎤 After a full run, two questions, yes or no. Did you look up more than you looked down? Did each part start at the minute written at its top? Reply with the word run, then your two answers, in order: run yes no.",
        "rate_ok": "✅ Kept: two yeses. Run it again the same way.",
        "run_no_look": "👀 A no on looking up means the notes hold too many words, or a sentence you wrote in full is not learned yet. Cut the notes back to three words a line, and say that sentence until it comes without the page.",
        "run_no_time": "⏱ A no on the minutes asks you to decide your cuts now, at home. Time every full run, and write the minutes of each part beside your outline.",
        "rate_unknown": "🤔 I do not ask for a number. After a full run, answer two questions, yes or no. Reply with the word run, then your two answers: run yes no.",
        "audio_rate": "_After a full run, two questions, yes or no: did you look up more than you looked down? Did each part start at the minute written at its top? Reply with the word run, then your two answers, in order: run yes no._",
        "debrief_no_date": "📅 This version has no Sunday; the debrief comes after the talk is given.",
        "debrief_too_soon": "📅 The talk is on {date}, in {days} days; the debrief comes the day after.",
        "debrief_ask": "📝 Three answers, from the box “After the talk” on your talk sheet: what worked, what did not work, and the one thing you will do differently next time. Reply with the word debrief, then your three answers, separated by |: debrief what worked | what did not | the one thing.",
        "debrief_ok": "📝 *Debrief kept for “{name}”.* The talk is marked given.",
        "debrief_next": "Today, record the worst minute again. When you prepare your next talk, I will show you the one thing first. Mark a point mastered once you own it (mark mastered 8).",
        "mastered_ask": "🏁 Which study point, 1 to 20? E.g. mark mastered 8.",
        "mastered_needs_debrief": "🏁 Mastery comes after the debrief of the talk; give the three answers first.",
        "mastered_ok": "🏁 Marked mastered: {point}. The counsel you get at the hall will tell you if it holds.",
        "progress_none": "📈 No record yet. Your progress starts once you choose study points, get an evaluation or answer the two rehearsal questions.",
        "progress_title": "📈 *Your progress, by study point*",
        "progress_focused": "focus {n}×",
        "progress_mastered": "mastered {date}",
        "export_ok": "✅ *Manuscript assembled for “{name}”*\nSee it in SiYuan: {url}\n\nNext: memory cards (Study tools › Anki deck), or notes in SiYuan.",
        "export_failed": "⚠️ I could not assemble the manuscript for “{name}”.",
        "cost": "💰 *AI spending this session*\nWords in: {prompt:,}\nWords out: {completion:,}\nTotal: {total:,}\nEstimate: ~${usd:.4f}",
        "deck_none": "⚠️ No cards found for “{what}”.",
        "siyuan_not_configured": "⚠️ SiYuan is not set up here; the notes have nowhere to go.",
        "siyuan_ok": "✅ *Sent to SiYuan*\nCards: {n}\nSee: {url}",
        # ── Recordings and the deck ──
        "rec_months": "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec",
        "rec_minutes": "of {m} min",
        "rec_minutes_invented": "of {m} min, a default, not the outline's",
        "rec_talk_n": "talk {talk}",
        "rec_part_n": "part {part}",
        "rec_target_whole": "the whole talk",
        "rec_target_first_minute": "the first minute",
        "rec_target_last_minute": "the last minute",
        "rec_target_delivery": "the delivery",
        "rec_slot_book": "the book, {unit}, step {day}",
        "rec_slot_book_unit": "the book, {unit}",
        "rec_slot_anchor": "the monthly anchor, {month}",
        "rec_slot_inbox": "the inbox",
        "rec_take": "take {n}",
        "rec_day": "step {day}",
        "rec_quoted": "“{label}”",
        "rec_part_title": "Part {n}",
        "rec_part_row": "{n}. {title}",
        "rec_saved": "🎙️ Saved: {slot}, take {n}.",
        "rec_saved_again": "🎙️ Already saved: {slot}, take {n}.",
        "rec_not_saved": "⚠️ I could not keep that recording. Try sending it again.",
        "rec_does_not_play": "⚠️ That file does not play here; it is kept as it came.",
        "rec_does_not_play_short": "does not play",
        "rec_inbox_ask": "🎙️ Saved in the inbox ({n} waiting). Which part of talk {talk}? Reply with its number.",
        "rec_inbox_ask_talk": "🎙️ Saved in the inbox ({n} waiting). Which talk and part? For example: talk 75 part 2.",
        "rec_placed": "🎙️ {n} placed in {slot}: take {takes}.",
        "rec_nothing_waits": "📥 Nothing is waiting in the inbox.",
        "rec_part_not_found": "🤔 The outline has no part {part}. Its parts:\n{parts}",
        "rec_talk_not_found": "🤔 I do not have that talk, and I could not find its outline.",
        "rec_which_talk": "🤔 Which talk? For example: talk 75 part 2.",
        "rec_which_part": "🤔 Which part? For example: part 2.",
        "rec_which_take": "🤔 Which take? For example: part 2 take 3.",
        "rec_unit_unknown": "🤔 I cannot find that in the book. For example: book 1 step 1.",
        "rec_slot_unknown": "🤔 I could not tell where that goes. For example: talk 75 part 2.",
        "rec_sending": "🎧 On its way: {what}",
        "rec_send_off": "⚠️ I cannot send recordings yet: the line that sends them is not set up.",
        "rec_send_failed": "⚠️ The recording could not be sent. It is still saved; try again later.",
        "rec_too_big": "⚠️ The file is too big for WhatsApp ({mb} MB); it stays saved here.",
        "rec_what_take": "{slot}, take {n}, {when}",
        "rec_what_pair": "{slot}: take {a}, then take {b}",
        "rec_what_book_pair": "the book, {unit}: the first step, then the last",
        "rec_what_anchors": "the monthly anchors, one after another",
        "rec_what_original": "the original file, {slot}, take {n}",
        "rec_whole_best": "the whole of talk {talk}, part by part, the best of each (or the latest, where none is marked best): {dur}",
        "rec_whole_latest": "the whole of talk {talk}, part by part, the latest of each: {dur}",
        "rec_whole_missing": "Missing: part {parts}.",
        "rec_whole_none": "🎙️ No part of talk {talk} is recorded yet.",
        "rec_compare_need_two": "🎙️ {slot}: two takes are needed to compare.",
        "rec_book_pair_none": "📖 The book, {unit}: to compare, I need a recording of the first step and of a later one.",
        "rec_none": "🎙️ No recordings yet. Send a voice note to start.",
        "rec_none_here": "🎙️ No recording for {slot}.",
        "rec_no_take_n": "🎙️ There is no take {n} in {slot}.",
        "rec_list_title": "🎙️ *Your recordings*",
        "rec_list_title_part": "🎙️ *{slot}*",
        "rec_list_title_book": "📖 *The book, {unit}*",
        "rec_list_part": "• {what}: {count} recorded, the latest {when}{best}",
        "rec_list_best": "best: take {n}",
        "rec_list_inbox": "📥 The inbox: {count} waiting for a part.",
        "rec_list_book": "📖 The book: {units}",
        "rec_list_anchors": "🗓 Monthly anchors: {months}",
        "rec_list_hint": "To hear one, reply with its part number (or, for example: part 2 take 3).",
        "rec_inbox_title": "📥 *The inbox*, waiting for a part",
        "rec_inbox_empty": "📥 The inbox is empty.",
        "rec_anchors_title": "🗓 *The monthly anchors*",
        "rec_anchors_none": "🗓 No monthly anchor yet.",
        "rec_before_ok": "🏷 The next recordings go to {slot}, for {minutes} minutes or until you name another.",
        "rec_active_talk": "🎙️ New recordings go to talk {talk}. Name the part, for example: part 2.",
        "rec_active_part": "🎙️ New recordings go to talk {talk}, part {part}, until you change it.",
        "rec_best_ok": "⭐ {slot}, take {n} is now the best.",
        "rec_label_ok": "🏷 {slot}, take {n}: “{label}”.",
        "rec_label_cleared": "🏷 {slot}, take {n}: the name is removed.",
        "rec_delete_ok": "🗑 Deleted: {slot}, take {n}. The file is kept; it can be restored.",
        "rec_restore_ok": "↩️ Restored: {slot}, take {n}.",
        "rec_restore_already": "↩️ {slot}, take {n} was not deleted.",
        "rec_move_ok": "➡️ {slot}, take {n} is now {dest}, take {m}.",
        "rec_also_ok": "➕ {slot}, take {n} now also counts for {dest}, take {m}.",
        "rec_also_already": "✅ {slot}, take {n} already counts for {dest}, take {m}.",
        "rec_also_inbox": "🤔 That recording is still in the inbox: move it to a part first.",
        "rec_not_yours": "🔒 Recordings are for the owner of this line only.",
        "rec_no_media": "🎙️ That message has no sound or video in it.",
        "rec_sweep_found": "🎙️ I found {n} recording(s) I had missed, now in the inbox. Which part? Reply with its number.",
        "rec_help": (
            "🎙️ *Recordings*\n"
            "Send a voice note: it is kept for the part you work on, or in the inbox.\n"
            "• for part 2: what comes next goes to part 2\n"
            "• talk 75 part 2: new recordings go to this talk and part until you change it\n"
            "• recordings: the list · recordings part 2\n"
            "• play part 2 (latest, first, best, take 3)\n"
            "• compare part 2 (take 1 and 4)\n"
            "• whole talk (best, latest)\n"
            "• best part 2 take 3 · label part 2 take 3: slow (names it “slow”)\n"
            "• move part 2 take 3 to part 4 · delete part 2 take 3 · restore part 2 take 3\n"
            "• also book 1 step 1 take 1 to anchor: the same recording counted twice\n"
            "• book 1 step 1 · book 1 compare · anchor · anchors\n"
            "• original part 2 take 3: the file as it came"
        ),
        "deck_activating": "🧠 The cards of talk {talk} are being switched on in Anki; they show after your phone syncs.",
        "deck_no_tool": "⚠️ The cards cannot be switched on: the Anki tool or its credentials are not set up here.",
        "deck_which_talk": "🤔 Which talk? Choose a talk first, then ask for its cards again.",
        "deck_in_anki": "🧠 The cards of {what} are already in Anki; there is no file to download. Sync Anki on your phone.",
        "deck_not_s34": "🤔 This talk is not one of the public talk outlines (S-34): it has no cards in Anki.",
        # ── The decks by study point, the outdated outline, the wake ──
        "focus_deck": "🧠 In Anki, the cards of these points come first now: the brochure's, the textbook's studies and the fresh cases. They show after your phone syncs.",
        "focus_deck_no_tool": "⚠️ The cards of these points cannot be brought forward in Anki: the Anki tool or its credentials are not set up here.",
        "deck_outdated": "⚠️ Talk {talk}: the {lang} outline is older than the {twin} one, so its parts or minutes may differ; each card shows the date of its outline. The {twin} deck of this talk is in Anki too.",
        "deck_outdated_alone": "⚠️ Talk {talk}: the parts of the {lang} outline do not add up to its length, so the outline may be out of date; each card shows the date of its outline.",
        "deck_outdated_subject": "Talk {talk}: an older outline",
        "deck_woke_subject": "New cards in Anki",
        "deck_woke_both": "🧠 You know the brochure's twenty study points by number now, so the textbook's studies ({be}) and the fresh cases in English ({cases}) are awake in Anki; sync Anki on your phone to see them.",
        "deck_woke_be": "🧠 You know the brochure's twenty study points by number now, so the textbook's studies are awake in Anki ({be}); sync Anki on your phone to see them.",
        "deck_woke_cases": "🧠 You know the brochure's twenty study points by number now, so the fresh cases in English are awake in Anki ({cases}); sync Anki on your phone to see them.",
        "deck_woke_cases2": "🧠 You know the first fresh cases well now, so a second set of new scenes is awake in Anki ({cases}); sync Anki on your phone to see them.",
        "audio_undecodable": "⚠️ That audio file does not play; it cannot be measured.",
    },
}


def _default_lang() -> str:
    """The operator's setting (settings.json, then TALKPREP_LANG), else Kreyòl."""
    try:
        from app.graph.tools.settings import get_setting
        value = get_setting("reply_language")
    except Exception:
        value = None
    return str(value or os.getenv("TALKPREP_LANG", "") or "ht")


def lang_of(args: dict | None) -> str:
    raw = str((args or {}).get("lang") or _default_lang()).strip().lower()
    return _ALIASES.get(raw, "ht")


def t(key: str, args: dict | None = None, **fmt) -> str:
    """The line for ``key`` in the caller's language, formatted."""
    lang = lang_of(args)
    text = T.get(lang, T["ht"]).get(key) or T["ht"][key]
    return text.format(**fmt) if fmt else text


def publication_name(code: str, args: dict | None = None) -> str:
    code = (code or "").strip().lower()
    return PUBLICATIONS.get(lang_of(args), PUBLICATIONS["ht"]).get(code) or code.upper()


def deck_language(code: str, args: dict | None = None) -> str:
    """The name of a deck's language (ht, en, fr, es) as a sentence says it."""
    key = str(code or "").strip().lower()
    return DECK_LANGUAGES.get(lang_of(args), DECK_LANGUAGES["ht"]).get(key) or key


def language_name(language_id, args: dict | None = None) -> str:
    key = str(language_id)
    return LANGUAGE_IDS.get(lang_of(args), LANGUAGE_IDS["ht"]).get(key) or key
