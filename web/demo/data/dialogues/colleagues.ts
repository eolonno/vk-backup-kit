/** Colleagues. Тася tests software; Даша too, Тимур writes it, Tomas works in another office. */
export const DASHA = `
# h=9-11 wd=1-5 w=4
- {=ты уже в офисе?|займёшь мне место у окна?|кофе берём?|ты сегодня из дома или тут?}
+ {=тут, у окна держу оборону|уже держу, и стул тоже|берём, встречаемся у лифта|из дома, у меня кабель и тишина}
- {=иду к тебе|спасибо, ты человек|мне как обычно|завидую}
+ {ахах|жду|я с печеньем, между прочим}

# h=10-17 wd=1-5 w=5
- {у тебя тоже {rbug}?|посмотри, пожалуйста: {rbug}|мне кажется или {rbug}?}
+ {сейчас проверю|о, у меня тоже|у меня нет, какая версия?|опять?! мы это закрывали}
~{min}
+ {воспроизвела, завожу|{ticket}, добавь туда свой пример|только в одном браузере, в другом чисто|на стенде есть, на проде нет, выдыхаем}
- {ты быстрая|добавила|ок, отдам Тимуру, порадую|запишу шаги}

# h=11-13 wd=1-5 w=3
+ {пойдёшь на обед?|я голодная, ты?|в столовой сегодня что?}
- {пойдём в {cafe:to}?|{dish}, судя по запаху|через {min} минут, дописываю|я уже поела, но посижу с тобой}
+ {давай|тогда беру куртку|жду у турникета|бегу занимать стол}

# h=10-18 wd=1-5 w=3
- {=на этом созвоне хоть кто-то нас слышит?|если он ещё раз скажет «быстренько», я уйду в садоводы|я считаю слово «синергия», уже шесть|можно я выключу камеру и поплачу?}
+ {=я рисую котиков на полях|в садоводы вместе|ставлю на девять к концу|держись, осталось {min} минут}
- {=покажи котиков|договорились, ты теплица, я грядки|всё, победила: девять|он смотрит прямо на нас}

# h=11-18 wd=1-5 w=3
+ {напиши мне чек-лист по {оплате|регистрации|отчётам}, если есть|у тебя остались тестовые данные для {оплаты|доставки}?|где лежит инструкция по стенду?}
- {в общей папке, называется «новая новая»|сейчас скину|есть, но им сто лет|держи: {link}} 
+ {спасибо!|спасла|кто придумывает эти названия|нашла}

# h=11-17 wd=1-5 w=2
- держи таблицу @doc:sheet
+ {открылась, спасибо|там два листа, какой верный?|супер, смотрю}
- {второй|оба, но второй свежее|если что, я рядом}

# h=17-19 wd=1-5 w=3
- {домой?|ты скоро? пойдём вместе до метро|я всё, мозг закрыт до завтра}
+ {пять минут, и бегу|иди, я ещё с отчётом|закрываю крышку, пошли|мой мозг ушёл в обед}
- {жду внизу|не засиживайся|держись там|хорошего вечера!}

# h=19-22 w=2
- {посмотрела {film:a}|слушай, {series:a} ты смотрела?}
+ {нет, стоит?|да! только без спойлеров|на какой ты серии?}
- {liked}
+ {всё, вечером включаю|беру|спасибо, а то выбирали бы час}

# h=12-20 w=2 from=2025-04-14
- {как Гречка?|срочно нужна кошка, день тяжёлый|что делает Гречка?|пришли кошку, у меня созвон на час|покажи кошку, я грущу|Барон спрашивает, как там Гречка|как там наша пушистая коллега?}
+ {{catdeed}|держи, лечебное} @photo:cat
- {стало легче|мой пёс передаёт ей уважение|поставила на рабочий стол}

# h=9-12 wd=1-5 w=2 max=8
- {я сегодня заболела, прикроешь на созвоне?|задержусь, {late}, скажи там}
+ {конечно, лечись|прикрою|скажу, не торопись}
~100
+ {ничего не пропустила: решили решить потом|там перенесли на завтра|всё спокойно, тебе привет}
- {спасибо, ты чудо|как всегда|с меня кофе}

# h=10-18 wd=1-5 w=3
+ {workpain}
- {ты не одна|а у меня то же самое, только громче|пойдём постоим у окна|шоколадка в верхнем ящике, бери}
+ {иду|спасибо, уже взяла две|окно лечит|давай напишем об этом сериал}

# on=2024-12-20 at=12:30
- ты кого тянешь в «тайном Санте»?
+ не скажу, но это человек, который любит кактусы
- значит, Тимур
+ НЕ СКАЖУ
- значит, точно Тимур

# on=2025-05-16 at=18:40
- релиз выкатили, и ничего не упало
+ не говори вслух!
- упало
+ ну вот

# on=2026-03-10 at=17:10
- это правда?? ты теперь наша начальница?
+ старшая группы, это другое
- можно мне отпуск, стул и собаку в офис?
+ стул можно
- за тебя очень рада, честно. лучше выбрать не могли

# on=2026-09-14 at=09:40
- кольцо!!! я увидела через стекло переговорки
+ я весь созвон держала руку под столом 😄
- весь отдел уже скидывается, сделай вид, что не знаешь
`;

export const TIMUR = `
# h=10-18 wd=1-5 w=6
+ {привет! {rbug}|Тимур, смотри: {rbug}|нашла кое-что: {rbug}} {@photo:screen||||}
- {это не баг|у меня работает|ого. шаги есть?|на какой ветке?|так и должно быть, наверное}
+ {в {ticket} всё расписала|на твоём компьютере работает всё, даже чайник|на общем стенде, сборка {build}|покажу у тебя за столом?}
~{big}
- {нашёл, сравнивал не то|поправил, проверь на стенде|воспроизвёл, стыдно|это старый код, никто не помнит, зачем он}
+ {проверила, работает|спасибо, закрываю|почти: теперь то же самое, но слева|чисто!}
- {🎉|фух|слева не считается|завтра посмотрю}

# h=10-18 wd=1-5 w=3
- {сборка {build} на стенде, посмотришь?|выкатил исправления, можно мучить|готово, бей}
+ {начинаю|после обеда, сейчас созвон|уже ломаю|ок, часа два мне}
~120
+ {=всё зелёное, даже странно|два мелких, один весёлый, завела|можно в релиз|сломалось с третьей попытки, прости}
- {=это подозрительно, проверь ещё раз|весёлый видел, я смеялся|релизимся|не прощаю, но чиню}

# h=11-18 wd=1-5 w=2
- {=ты в офисе? кактус мой полей, пожалуйста|глянь, у меня на столе ноутбук закрыт?|какой пароль от вайфая в переговорке?}
+ {=полила, стоит гордо|закрыт, и сверху чья-то кружка|он на стене написан}
- {=он передавал спасибо|кружка моя|на какой именно стене?}

# h=12-18 w=1
- {=смотри, как я назвал переменную три года назад|комментарий 2016 года: «временно»|функция называется doItRight2} @photo:screen
+ {=в рамочку и на стену|ничто так не постоянно|боюсь спросить, где первая}

# on=2025-05-16 at=19:05
- кто трогал настройки?
+ мы все смотрим на тебя
- это был я
+ чиним?
- уже. никому не говори
+ Даша уже рисует открытку

# on=2026-03-11 at=10:20
- поздравляю с повышением. теперь мои баги официально твоя проблема
+ они всегда были твоя проблема
- пора менять традиции
`;

export const TOMAS = `
# h=10-12 wd=1-5 w=3
- {Good morning! How is the weather in your office?|Morning! Did you sleep, or did you test all night?|Hi Tasya, ready for Monday? Wait, what day is it?|Hello from a very grey harbour}
+ {Morning! Grey outside, coffee inside|I slept, the tests ran without me|Good morning! It is raining sideways|Hi! Sunny, I am suspicious}
- {Same here, minus the coffee|Ha, sounds familiar|Lucky you|Our coffee machine says "please wait" since Tuesday|I am on my second tea already|Send some of that over here}

# h=10-18 wd=1-5 w=6
- {Quick question: is it known that {bug}?|I think I found something: {bug}|Our customer says that {bug}. Can you reproduce it?}
+ {Let me check|Oh no, again?|Which version do you have?|Give me ten minutes}
~{min}
+ {=Yes, I can see it too. It is {ticket} now|Confirmed, but only in one browser|Not on my side. Could you send me a screenshot?|Fixed in build {build}, I think you have the old one}
- {=Perfect, thank you!|You are fast|Of course, here it is @photo:screen|I updated, and it is gone. Magic}
+ {=Thanks for the good description, by the way|You have a good eye, nobody here saw it|Thanks! Timur will be thrilled|Great, closing it}

# h=10-12 wd=1-5 w=3
+ {=Can we move our call to three?|Do you have time for a short call after lunch?|Is the demo still tomorrow at ten?|Could you look at my text? My English only wakes up after lunch}
- {=Sure, three is fine|Yes, but short means short this time|It is, and I have not started|Your English is better than my Monday brain, send it}
+ {=Thank you! I will send an invitation|I promise: fifteen minutes|Then we suffer together|You are kind}
- {=See you there|Bring good news|Let's do it|Anytime}

# h=15-19 w=3
- {=I made {edish} yesterday, half of it is still in the oven, I think|My daughter lost a tooth and wrote an invoice for it|I saw {esaw}|We had {edish} in the canteen, people were clapping}
+ {=How is the oven?|Ha, I love that. Did you pay?|Please tell me there is a photo|That made my day}
- {=The oven will recover. And what are you up to?|I did, with a discount. And you, busy day?|Sadly no, my hands were full. What is new there?|Come and try it one day! How is your week?}
+ {Good! We went for a long walk yesterday and got lost twice|Quiet. Everybody is on holiday, so I can think|Three meetings and one useful sentence|Learning irregular verbs, pray for me|Hunting a bug that only comes on Thursdays|Fine! Counting the days until Friday}

# h=11-18 w=2
+ {=How do you say "ни пуха ни пера" in English?|Is it "in the weekend" or "at the weekend"?|What is a polite way to say "I told you so"?|Is "actually" rude?}
- {=Break a leg, I guess? Nobody will break anything, promise|Both exist somewhere, say "this weekend" and relax|"Interesting, as mentioned earlier"|Only if you start every sentence with it}
+ {=I will write that down|English is strange|Perfect, I need that today|Actually, that helps} 
- {Anytime|You should hear our dialect|😄}

# h=11-18 w=2 max=7
- Here is the {agenda|summary|plan} from today @doc:pdf
+ {Thank you, got it|Page two is empty, is that the plan?|Reading it now}
- {That is my favourite page|Let me know if something is missing|No rush}

# on=2024-12-20 at=16:30
- We close the office in an hour. Happy holidays to you and the team!
+ Happy holidays, Tomas! Will you ski?
- I will sit next to people who ski, with cake
+ That is the best discipline

# on=2025-02-12 at=11:15
+ I signed up for an English course, so next year I can argue with you properly
- You already argue properly, only slower
+ Then expect speed

# on=2025-11-05 at=14:20
- I will be in your city for the workshop next Tuesday!
+ Really? I will show you the best soup in town
- I came for the soup, the workshop is an excuse

# on=2025-11-11 at=21:40
- Thank you for the tour. The soup was as promised, and your trams are beautiful @photo:city*2
+ It was so nice to finally meet you! You are taller than your video
- And you are louder than your microphone. Greetings to Lyova!

# on=2026-03-12 at=10:10
- I heard the news. Congratulations, team lead!
+ Thank you! I have a spreadsheet and no idea
- That is the whole job, you are ready

# on=2026-09-15 at=10:05
+ Small news: I am getting married in May
- That is not small! Congratulations to you both!
- We will send you something useless and beautiful
+ My favourite category
`;
