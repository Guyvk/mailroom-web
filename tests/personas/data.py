"""The ten people of the persona lab. Everything here is MADE UP: invented names, example.* addresses.

A persona is data only: profile, goals, mailboxes, people, the topics they write about (in their language
and trade), projects, and the pack they pick at first sign-in. `build_mail(persona)` turns that into 80-150
messages per persona with a fixed seed, so every run sees the same mail and the lab can be compared round by round.
"""
import random
from datetime import datetime, timedelta, timezone

NOW = datetime(2026, 11, 17, 12, 0, tzinfo=timezone.utc)

# topic = (subject, body, kind); kind is "work" (a person writes) or "bulk" (list mail) or "auto" (noreply).
PERSONAS = [
 dict(id="creative", name="Noor Visser", lang="en", pack="creative", phone_only=False, a11y=False,
      profile="Freelance musician and designer, two mailboxes, a mix of English and Dutch clients.",
      goals=["See who I owe a reply", "Keep bookings, labels and clients apart", "Follow gigs from first mail to paid"],
      mailboxes=[("Studio", "noor@studio-visser.example"), ("Music", "noor@noormusic.example")],
      people=[("Fenna de Wit", "fenna@festival-noord.example", "festival"), ("Marc Dubois", "marc@label-bleu.example", "label"),
              ("Sam Okafor", "sam@brightbrand.example", "client"), ("Lotte Smit", "lotte@galerie-smit.example", "client"),
              ("Joris Bakker", "joris@clubzuid.example", "venue"), ("Ines Rocha", "ines@sync-licensing.example", "label"),
              ("Tess Hoekstra", "tess@printhouse.example", "supplier"), ("Omar Haddad", "omar@kleinfilm.example", "client")],
      topics=[("Booking request for 14 March", "Hi Noor, are you free on 14 March for a 45 minute set? Fee is open to discussion.", "work"),
              ("Logo options for the spring campaign", "Hello Noor, we looked at the three logo options and have a few questions about the second one.", "work"),
              ("Licence for the track 'Slow Harbour'", "Dear Noor, we would like to licence 'Slow Harbour' for a short film. Could you send your terms?", "work"),
              ("Invoice 2026-041 for the poster", "Please find invoice 2026-041 attached. Payment within 14 days.", "work"),
              ("Offerte voor de albumcover", "Hoi Noor, kun je een offerte sturen voor de albumcover en de posters?", "work"),
              ("Soundcheck times for Saturday", "Hi, soundcheck is at 17:00, doors at 20:00. Can you confirm?", "work"),
              ("Newsletter: new plugins this month", "This month: five new plugins for producers.", "bulk"),
              ("Your streaming statement is ready", "Your statement for October is ready to view.", "auto")],
      projects=[("Spring campaign logo", "Sam Okafor", "Talking"), ("Slow Harbour licence", "Ines Rocha", "Open"),
                ("Festival Noord 14 March", "Fenna de Wit", "Waiting on them")],
      categories_wanted=["Bookings", "Labels", "Clients"], tag_names=["festival", "label", "client", "venue"]),
 dict(id="consultant", name="Priya Raman", lang="en", pack="consulting", phone_only=False, a11y=False,
      profile="Solo business coach. Leads come by mail, then a discovery call, a proposal, a signed contract.",
      goals=["Never let a lead go cold", "Chase proposals politely", "See what is unpaid"],
      mailboxes=[("Coaching", "priya@raman-coaching.example"), ("Personal", "priya.raman@mail.example")],
      people=[("Daniel Ford", "daniel@fordlogistics.example", "lead"), ("Helen Marsh", "helen@marshcare.example", "lead"),
              ("Kofi Mensah", "kofi@mensahbuild.example", "client"), ("Aisha Khan", "aisha@khanlegal.example", "client"),
              ("Peter Lindqvist", "peter@lindqvist.example", "lead"), ("Maya Torres", "maya@torresdesign.example", "client")],
      topics=[("Enquiry about leadership coaching", "Hello Priya, I lead a team of 12 and would like to discuss coaching. Do you have time for an intro call?", "work"),
              ("Proposal for the six-month programme", "Thanks for the proposal. Two questions about the schedule before we sign.", "work"),
              ("Invoice 118 is overdue", "Reminder: invoice 118 was due last week. Please confirm payment.", "work"),
              ("Discovery call on Thursday?", "Could we move our discovery call to Thursday at 15:00?", "work"),
              ("Contract signed, next steps", "We signed the contract. What do you need from us before the first session?", "work"),
              ("Weekly coaching tips", "Seven habits of calm leaders.", "bulk"),
              ("Your calendar booking was confirmed", "A new booking was added to your calendar.", "auto")],
      projects=[("Ford Logistics coaching", "Daniel Ford", "Talking"), ("Marsh Care workshop", "Helen Marsh", "Open"),
                ("Mensah six-month programme", "Kofi Mensah", "Active")],
      categories_wanted=["Leads", "Proposals", "Invoices"], tag_names=["lead", "client", "referral"]),
 dict(id="pr", name="Eva van Dijk", lang="nl", pack="pr", phone_only=False, a11y=False,
      profile="PR-medewerker bij een klein bureau. Journalisten, klanten, persberichten.",
      goals=["Journalisten per medium taggen", "Weten wie nog antwoord wacht", "Persberichten bijhouden"],
      mailboxes=[("Bureau", "eva@vandijk-pr.example"), ("Persdesk", "persdesk@vandijk-pr.example")],
      people=[("Bram Koster", "bram@dagblad-noord.example", "journalist"), ("Sanne Prins", "sanne@radiozuid.example", "journalist"),
              ("Hugo Meijer", "hugo@techblad.example", "journalist"), ("Fatima El Amrani", "fatima@groenfood.example", "client"),
              ("Willem Dekker", "willem@bouwgroep-dekker.example", "client"), ("Lieke Mulder", "lieke@lifestylemag.example", "journalist")],
      topics=[("Persbericht over de nieuwe winkel", "Hoi Eva, mag ik het persbericht en een foto ontvangen voor morgen?", "work"),
              ("Interview aanvraag", "Beste Eva, kunnen we deze week een interview plannen met jullie directeur?", "work"),
              ("Offerte persreis", "Dag Eva, wat kost de persreis naar Rotterdam? Graag een offerte.", "work"),
              ("Embargo tot dinsdag?", "Klopt het dat het embargo tot dinsdag 9:00 loopt?", "work"),
              ("Factuur oktober", "Bijgaand de factuur voor oktober. Betaling binnen 30 dagen.", "work"),
              ("Nieuwsbrief: mediaoverzicht van de week", "Alle persberichten van deze week op een rij.", "bulk"),
              ("Uw abonnement is verlengd", "Uw abonnement is automatisch verlengd.", "auto")],
      projects=[("Opening winkel Groen Food", "Fatima El Amrani", "Talking"), ("Persreis Rotterdam", "Hugo Meijer", "Open")],
      categories_wanted=["Journalisten", "Klanten"], tag_names=["dagblad", "radio", "vakblad"]),
 dict(id="jobseeker", name="Jonas Weber", lang="de", pack="jobseek", phone_only=False, a11y=False,
      profile="Sucht eine neue Stelle als Produktmanager. Recruiter, Bewerbungen, keine Kunden.",
      goals=["Jede Bewerbung im Blick", "Auf Recruiter rechtzeitig antworten", "Gesprächstermine nicht verpassen"],
      mailboxes=[("Privat", "jonas.weber@mail.example"), ("Bewerbungen", "j.weber.jobs@mail.example")],
      people=[("Katrin Schulz", "katrin.schulz@personal-nord.example", "recruiter"), ("Tobias Brandt", "t.brandt@softwerk.example", "hiring"),
              ("Mareike Lang", "mareike@talentbridge.example", "recruiter"), ("Stefan Vogel", "stefan.vogel@energiehaus.example", "hiring"),
              ("Julia Neumann", "julia@referral-freund.example", "referral")],
      topics=[("Ihre Bewerbung als Produktmanager", "Guten Tag Herr Weber, vielen Dank für Ihre Bewerbung. Hätten Sie Zeit für ein erstes Gespräch?", "work"),
              ("Einladung zum Vorstellungsgespräch", "Wir laden Sie zum Vorstellungsgespräch am Donnerstag um 10 Uhr ein. Bitte bestätigen Sie den Termin.", "work"),
              ("Angebot: Vertrag und Gehalt", "Anbei das Angebot. Bitte melden Sie sich bei Rückfragen.", "work"),
              ("Absage zu Ihrer Bewerbung", "Leider müssen wir Ihnen mitteilen, dass wir uns für andere Kandidaten entschieden haben.", "work"),
              ("Neue Stellen für Sie", "Zwölf neue Stellen passend zu Ihrem Profil.", "bulk"),
              ("Ihre Bewerbung ist eingegangen", "Wir haben Ihre Bewerbung erhalten.", "auto")],
      projects=[("Softwerk, Produktmanager", "Tobias Brandt", "Interview"), ("Energiehaus, Senior PM", "Stefan Vogel", "Applied")],
      categories_wanted=["Recruiter", "Bewerbungen"], tag_names=["recruiter", "referral"]),
 dict(id="trades", name="Rui Fernandes", lang="pt", pack="trades", phone_only=True, a11y=False,
      profile="Dono de uma pequena oficina e loja. Usa só o telemóvel. Orçamentos, obras, faturas de fornecedores.",
      goals=["Responder depressa a clientes", "Ver os orçamentos pendentes", "Não perder faturas"],
      mailboxes=[("Oficina", "rui@oficina-fernandes.example"), ("Loja", "loja@oficina-fernandes.example")],
      people=[("Marta Gomes", "marta@casa-gomes.example", "client"), ("António Pinto", "antonio@pinto-materiais.example", "supplier"),
              ("Carla Sousa", "carla@sousa-reformas.example", "client"), ("Nuno Alves", "nuno@alves-tintas.example", "supplier"),
              ("Beatriz Lima", "beatriz@limaarquitetos.example", "client")],
      topics=[("Orçamento para a cozinha", "Bom dia Rui, pode enviar um orçamento para remodelar a cozinha? Obrigada.", "work"),
              ("Visita à obra na quinta-feira", "Podemos marcar a visita à obra para quinta às 9h?", "work"),
              ("Fatura 5521 de outubro", "Segue a fatura 5521. Pagamento a 30 dias.", "work"),
              ("Encomenda de tintas", "A sua encomenda de tintas já está disponível para levantamento.", "work"),
              ("Promoções da semana", "Descontos em ferramentas esta semana.", "bulk"),
              ("Confirmação de pagamento", "Recebemos o seu pagamento.", "auto")],
      projects=[("Cozinha Marta Gomes", "Marta Gomes", "Talking"), ("Reforma Carla Sousa", "Carla Sousa", "Active")],
      categories_wanted=["Orçamentos", "Fornecedores"], tag_names=["cliente", "fornecedor"]),
 dict(id="academic", name="Dr. Claire Moreau", lang="en", pack="academic", phone_only=False, a11y=False,
      profile="Researcher in linguistics. Students, co-authors, reviews, grants, conferences. Writes in English and French.",
      goals=["Answer students before deadlines", "Track grant and review deadlines", "Keep conference mail together"],
      mailboxes=[("University", "claire.moreau@uni-lyon.example"), ("Journal", "c.moreau@journal-ling.example")],
      people=[("Thomas Bernard", "thomas.bernard@student.uni-lyon.example", "student"), ("Alice Chen", "alice.chen@uni-oslo.example", "coauthor"),
              ("Pierre Lefèvre", "pierre.lefevre@editor-journal.example", "editor"), ("Sofia Ricci", "sofia.ricci@student.uni-lyon.example", "student"),
              ("Hans Müller", "hans.mueller@grantboard.example", "grant")],
      topics=[("Draft of chapter three", "Dear Professor Moreau, here is the draft of chapter three. Could you comment before Friday?", "work"),
              ("Review request: manuscript 2291", "We would be grateful if you could review manuscript 2291 within four weeks.", "work"),
              ("Demande de lettre de recommandation", "Bonjour Madame, pourriez-vous m'écrire une lettre de recommandation avant le 5 décembre ?", "work"),
              ("Grant report deadline", "The interim report for your grant is due on 15 December.", "work"),
              ("Call for papers: Syntax Days 2027", "The call for papers is open until 20 January.", "bulk"),
              ("Your submission was received", "Thank you, your submission was received.", "auto")],
      projects=[("Grant interim report", "Hans Müller", "Waiting on them"), ("Paper with Alice Chen", "Alice Chen", "Active")],
      categories_wanted=["Students", "Reviews", "Grants"], tag_names=["student", "coauthor", "editor"]),
 dict(id="nonprofit", name="Lucía Navarro", lang="es", pack="nonprofit", phone_only=False, a11y=False,
      profile="Coordinadora de una asociación de barrio. Voluntarios, donantes, eventos.",
      goals=["Contestar a los voluntarios", "Agradecer las donaciones", "Seguir los eventos"],
      mailboxes=[("Asociación", "lucia@barrio-unido.example"), ("Donaciones", "donaciones@barrio-unido.example")],
      people=[("Diego Ramos", "diego.ramos@voluntario.example", "volunteer"), ("Elena Vidal", "elena.vidal@donante.example", "donor"),
              ("Pablo Ortega", "pablo@ayuntamiento-sur.example", "council"), ("Marina Cruz", "marina.cruz@voluntaria.example", "volunteer"),
              ("Raúl Castro", "raul@fundacion-sol.example", "donor")],
      topics=[("Quiero ser voluntario", "Hola Lucía, me gustaría ayudar en la comida del sábado. ¿Qué necesitáis?", "work"),
              ("Donación para el huerto", "Buenos días, quisiera hacer una donación para el huerto. ¿Cómo lo hago?", "work"),
              ("Permiso para la fiesta del barrio", "Necesitamos el formulario del permiso antes del viernes.", "work"),
              ("Recibo de donación", "Adjunto el recibo de su donación. Gracias.", "work"),
              ("Boletín del barrio", "Las noticias de este mes.", "bulk"),
              ("Pago recibido", "Hemos recibido el pago.", "auto")],
      projects=[("Fiesta del barrio", "Pablo Ortega", "Active"), ("Campaña de donaciones", "Raúl Castro", "Talking")],
      categories_wanted=["Voluntarios", "Donantes"], tag_names=["voluntario", "donante"]),
 dict(id="family", name="Hannah Brooks", lang="en", pack="family", phone_only=False, a11y=False,
      profile="Runs a household of five. School, health, bills, family. Does not want a projects tab.",
      goals=["Never miss a school note", "See which bills are due", "Hide what I never use"],
      mailboxes=[("Home", "hannah.brooks@mail.example"), ("Family", "brooks.family@mail.example")],
      people=[("Mrs Patel", "office@elmwood-school.example", "school"), ("Dr Evans", "reception@evans-clinic.example", "health"),
              ("Grandma Joan", "joan.brooks@mail.example", "family"), ("Mark Brooks", "mark.brooks@work.example", "family"),
              ("Swim club", "hello@swimclub.example", "club")],
      topics=[("Parents evening on Tuesday", "Dear parents, please confirm which slot suits you for parents evening.", "work"),
              ("Appointment reminder for Leo", "Please confirm Leo's appointment on Monday at 10:30.", "work"),
              ("Electricity bill due Friday", "Your bill of 84.20 is due on Friday.", "work"),
              ("Birthday plans for Sunday?", "Shall we do lunch on Sunday for Dad's birthday?", "work"),
              ("School newsletter", "News from Elmwood this week.", "bulk"),
              ("Your parcel is on its way", "Your parcel will arrive tomorrow.", "auto")],
      projects=[("Summer holiday booking", "Mark Brooks", "Open")],
      categories_wanted=["School", "Health", "Bills"], tag_names=["school", "family"]),
 dict(id="founder", name="Amir Haddad", lang="en", pack="founder", phone_only=False, a11y=False,
      profile="Seed-stage founder raising a round. Investors, team, customers.",
      goals=["Know which investors are waiting on me", "Move investors through the stages", "Keep team mail apart"],
      mailboxes=[("Company", "amir@lumenlabs.example"), ("Personal", "amir.haddad@mail.example")],
      people=[("Rebecca Stone", "rebecca@northwind-vc.example", "investor"), ("Julian Park", "julian@seedfund.example", "investor"),
              ("Nadia Petrov", "nadia@lumenlabs.example", "team"), ("Carlos Mendes", "carlos@bigcustomer.example", "customer"),
              ("Grace Liu", "grace@angelsyndicate.example", "investor")],
      topics=[("Intro: Amir <> Rebecca", "Rebecca, meet Amir. Amir is building Lumen Labs. Over to you two.", "work"),
              ("Follow-up after the pitch", "Thanks for the pitch. We have a few questions on retention and pricing.", "work"),
              ("Diligence request list", "Please upload the cap table and the last six months of metrics.", "work"),
              ("Term sheet draft", "Attached is our draft term sheet. Happy to talk it through.", "work"),
              ("Sprint review notes", "Notes from today's sprint review, two open questions for you.", "work"),
              ("Investor newsletter", "Funding news this week.", "bulk"),
              ("Payment received", "Your subscription payment was received.", "auto")],
      projects=[("Northwind VC", "Rebecca Stone", "Pitch"), ("Seedfund", "Julian Park", "Intro")],
      categories_wanted=["Investors", "Team", "Customers"], tag_names=["investor", "customer", "team"]),
 dict(id="lowvision", name="Walter Hughes", lang="en", pack="family", phone_only=False, a11y=True,
      profile="Retired engineer, low vision, 200 percent zoom, night mode, keyboard only, never uses a mouse.",
      goals=["Do every task with the keyboard", "Read everything at 200 percent", "Clear contrast and a visible focus"],
      mailboxes=[("Home", "walter.hughes@mail.example"), ("Club", "walter@chessclub.example")],
      people=[("Anne Hughes", "anne.hughes@mail.example", "family"), ("Pete Shaw", "pete@chessclub.example", "club"),
              ("Dr Lin", "reception@lin-eyecare.example", "health"), ("Bank of Lowmoor", "service@lowmoor-bank.example", "bank")],
      topics=[("Chess club on Thursday", "Walter, can you bring the clocks on Thursday?", "work"),
              ("Eye test appointment", "Please confirm your appointment for 3 December.", "work"),
              ("Statement for November", "Your November statement is ready.", "work"),
              ("Dinner on Saturday?", "Are you and Anne free for dinner on Saturday?", "work"),
              ("Club bulletin", "Fixtures for the winter league.", "bulk"),
              ("Parcel delivery notice", "Your parcel was delivered.", "auto")],
      projects=[("Garden shed repair", "Anne Hughes", "Open")],
      categories_wanted=["Health", "Club"], tag_names=["family", "club"]),
]


def _addr(name, email):
    return f"{name} <{email}>"


def build_mail(p, seed=None):
    """-> dict(inbox=[(mailbox_index, uid, raw-spec)], sent=[...], owed=[sender emails], total=n).
    raw-spec dicts: sender, to, subject, body, date, message_id, in_reply_to, extra."""
    rnd = random.Random(seed or p["id"])
    n_total = rnd.randint(88, 148)
    msgs, owed = [], []
    uid = 0
    people = p["people"]
    work = [t for t in p["topics"] if t[2] == "work"]
    bulk = [t for t in p["topics"] if t[2] == "bulk"]
    auto = [t for t in p["topics"] if t[2] == "auto"]
    me = [mb[1] for mb in p["mailboxes"]]
    owed_idx = set(rnd.sample(range(len(people)), 3))        # three people the user owes a reply: ground truth
    i = 0
    while len(msgs) < n_total:
        i += 1
        box = rnd.randrange(len(me))
        age = rnd.randint(1, 100)
        kind = rnd.random()
        if kind < 0.45 and len(owed) < 3:                    # a recent conversation I still owe
            person = people[sorted(owed_idx)[len(owed)]]
            t = work[len(owed) % len(work)]
            date = NOW - timedelta(days=rnd.randint(2, 9), hours=rnd.randint(0, 8))
            uid += 1
            msgs.append(dict(box=box, folder="INBOX", uid=uid, sender=_addr(person[0], person[1]), to=me[box],
                             subject=t[0], body=t[1], date=date, message_id=f"o{i}-{p['id']}@x.example"))
            owed.append(person[1])
        elif kind < 0.70:                                    # answered: they wrote, I replied later
            person = rnd.choice([x for k, x in enumerate(people) if k not in owed_idx] or people)
            t = rnd.choice(work)
            date = NOW - timedelta(days=age + 10, hours=rnd.randint(0, 8))
            mid = f"a{i}-{p['id']}@x.example"
            uid += 1
            msgs.append(dict(box=box, folder="INBOX", uid=uid, sender=_addr(person[0], person[1]), to=me[box],
                             subject=t[0], body=t[1], date=date, message_id=mid))
            uid += 1
            msgs.append(dict(box=box, folder="Sent", uid=uid, sender=me[box], to=_addr(person[0], person[1]),
                             subject="Re: " + t[0], body="Thank you, I will come back to you shortly.\n",
                             date=date + timedelta(hours=rnd.randint(1, 20)), message_id=f"r{i}-{p['id']}@x.example",
                             in_reply_to=mid))
        elif kind < 0.80:                                    # I wrote, they have not answered
            person = rnd.choice(people)
            t = rnd.choice(work)
            uid += 1
            msgs.append(dict(box=box, folder="Sent", uid=uid, sender=me[box], to=_addr(person[0], person[1]),
                             subject=t[0], body="Hello, just checking in on this.\n",
                             date=NOW - timedelta(days=age), message_id=f"s{i}-{p['id']}@x.example"))
        elif kind < 0.92 and bulk:
            t = rnd.choice(bulk)
            uid += 1
            msgs.append(dict(box=box, folder="INBOX", uid=uid, sender=f"Letters <news{i % 3}@letters{i % 4}.example>", to=me[box],
                             subject=f"{t[0]} ({i})", body=t[1], date=NOW - timedelta(days=age % 40, hours=i % 20),
                             message_id=f"b{i}-{p['id']}@x.example",
                             extra={"List-Unsubscribe": "<https://letters.example/u>", "Precedence": "bulk"}))
        else:
            t = rnd.choice(auto)
            uid += 1
            msgs.append(dict(box=box, folder="INBOX", uid=uid, sender=f"Service <noreply@service{i % 3}.example>", to=me[box],
                             subject=f"{t[0]} {i}", body=t[1], date=NOW - timedelta(days=age % 50, hours=i % 20),
                             message_id=f"n{i}-{p['id']}@x.example", extra={"Auto-Submitted": "auto-generated"}))
    return dict(messages=msgs, owed=owed, total=len(msgs))


def contact_rows(p):
    return [(n, e, r) for n, e, r in p["people"]]
