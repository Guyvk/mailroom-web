"""The ten people of the persona lab. Everything here is MADE UP: invented names, example.* addresses.

A persona is data only: profile, goals, mailboxes, people, the topics they write about (in English
and their trade), projects, and the pack they pick at first sign-in. `build_mail(persona)` turns that into 80-150
messages per persona with a fixed seed, so every run sees the same mail and the lab can be compared round by round.
"""
import random
from datetime import datetime, timedelta, timezone

NOW = datetime(2026, 11, 17, 12, 0, tzinfo=timezone.utc)

# topic = (subject, body, kind); kind is "work" (a person writes) or "bulk" (list mail) or "auto" (noreply).
PERSONAS = [
 dict(id="creative", name="Noor Visser", lang="en", pack="creative", phone_only=False, a11y=False,
      profile="Freelance musician and designer, two mailboxes, clients and labels.",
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
              ("Quote for the album cover", "Hi Noor, could you send a quote for the album cover and the posters?", "work"),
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
 dict(id="pr", name="Eva van Dijk", lang="en", pack="pr", phone_only=False, a11y=False,
      profile="PR officer at a small agency. Journalists, clients, press releases.",
      goals=["Tag journalists by outlet", "Know who is still waiting for an answer", "Keep track of press releases"],
      mailboxes=[("Agency", "eva@vandijk-pr.example"), ("Press desk", "persdesk@vandijk-pr.example")],
      people=[("Bram Koster", "bram@dagblad-noord.example", "journalist"), ("Sanne Prins", "sanne@radiozuid.example", "journalist"),
              ("Hugo Meijer", "hugo@techblad.example", "journalist"), ("Fatima El Amrani", "fatima@groenfood.example", "client"),
              ("Willem Dekker", "willem@bouwgroep-dekker.example", "client"), ("Lieke Mulder", "lieke@lifestylemag.example", "journalist")],
      topics=[("Press release about the new shop", "Hi Eva, may I have the press release and a photo for tomorrow?", "work"),
              ("Interview request", "Dear Eva, can we plan an interview with your director this week?", "work"),
              ("Quote for the press trip", "Hello Eva, what does the press trip to Rotterdam cost? A quote please.", "work"),
              ("Embargo until Tuesday?", "Is it right that the embargo runs until Tuesday 9:00?", "work"),
              ("Invoice for October", "Attached is the invoice for October. Payment within 30 days.", "work"),
              ("Newsletter: media roundup of the week", "All the press releases of this week in one list.", "bulk"),
              ("Your subscription was renewed", "Your subscription was renewed automatically.", "auto")],
      projects=[("Opening Groen Food shop", "Fatima El Amrani", "Talking"), ("Press trip Rotterdam", "Hugo Meijer", "Open")],
      categories_wanted=["Journalists", "Clients"], tag_names=["daily", "radio", "trade"]),
 dict(id="jobseeker", name="Jonas Weber", lang="en", pack="jobseek", phone_only=False, a11y=False,
      profile="Looking for a new job as a product manager. Recruiters, applications, no customers.",
      goals=["See every application", "Answer recruiters in time", "Never miss an interview"],
      mailboxes=[("Personal", "jonas.weber@mail.example"), ("Applications", "j.weber.jobs@mail.example")],
      people=[("Katrin Schulz", "katrin.schulz@personal-nord.example", "recruiter"), ("Tobias Brandt", "t.brandt@softwerk.example", "hiring"),
              ("Mareike Lang", "mareike@talentbridge.example", "recruiter"), ("Stefan Vogel", "stefan.vogel@energiehaus.example", "hiring"),
              ("Julia Neumann", "julia@referral-freund.example", "referral")],
      topics=[("Your application as product manager", "Dear Mr Weber, thank you for your application. Would you have time for a first conversation?", "work"),
              ("Invitation to an interview", "We invite you to an interview on Thursday at 10. Please confirm the time.", "work"),
              ("Offer: contract and salary", "Attached is the offer. Please get in touch with any questions.", "work"),
              ("Your application: outcome", "Unfortunately we have decided to go ahead with other candidates.", "work"),
              ("New vacancies for you", "Twelve new vacancies that match your profile.", "bulk"),
              ("Your application was received", "We have received your application.", "auto")],
      projects=[("Softwerk, product manager", "Tobias Brandt", "Interview"), ("Energiehaus, senior PM", "Stefan Vogel", "Applied")],
      categories_wanted=["Recruiters", "Applications"], tag_names=["recruiter", "referral"]),
 dict(id="trades", name="Rui Fernandes", lang="en", pack="trades", phone_only=True, a11y=False,
      profile="Owner of a small workshop and shop. Uses only the phone. Quotes, jobs, supplier invoices.",
      goals=["Answer customers quickly", "See the quotes still waiting", "Never lose an invoice"],
      mailboxes=[("Workshop", "rui@oficina-fernandes.example"), ("Shop", "loja@oficina-fernandes.example")],
      people=[("Marta Gomes", "marta@casa-gomes.example", "client"), ("António Pinto", "antonio@pinto-materiais.example", "supplier"),
              ("Carla Sousa", "carla@sousa-reformas.example", "client"), ("Nuno Alves", "nuno@alves-tintas.example", "supplier"),
              ("Beatriz Lima", "beatriz@limaarquitetos.example", "client")],
      topics=[("Quote for the kitchen", "Good morning Rui, can you send a quote to refit the kitchen? Thank you.", "work"),
              ("Site visit on Thursday", "Can we book the site visit for Thursday at 9?", "work"),
              ("Invoice 5521 for October", "Please find invoice 5521. Payment within 30 days.", "work"),
              ("Paint order", "Your paint order is ready for collection.", "work"),
              ("This week's offers", "Discounts on tools this week.", "bulk"),
              ("Payment confirmation", "We have received your payment.", "auto")],
      projects=[("Marta Gomes kitchen", "Marta Gomes", "Talking"), ("Carla Sousa refit", "Carla Sousa", "Active")],
      categories_wanted=["Quotes", "Suppliers"], tag_names=["customer", "supplier"]),
 dict(id="academic", name="Dr. Claire Moreau", lang="en", pack="academic", phone_only=False, a11y=False,
      profile="Researcher in linguistics. Students, co-authors, reviews, grants, conferences.",
      goals=["Answer students before deadlines", "Track grant and review deadlines", "Keep conference mail together"],
      mailboxes=[("University", "claire.moreau@uni-lyon.example"), ("Journal", "c.moreau@journal-ling.example")],
      people=[("Thomas Bernard", "thomas.bernard@student.uni-lyon.example", "student"), ("Alice Chen", "alice.chen@uni-oslo.example", "coauthor"),
              ("Pierre Lefèvre", "pierre.lefevre@editor-journal.example", "editor"), ("Sofia Ricci", "sofia.ricci@student.uni-lyon.example", "student"),
              ("Hans Müller", "hans.mueller@grantboard.example", "grant")],
      topics=[("Draft of chapter three", "Dear Professor Moreau, here is the draft of chapter three. Could you comment before Friday?", "work"),
              ("Review request: manuscript 2291", "We would be grateful if you could review manuscript 2291 within four weeks.", "work"),
              ("Request for a reference letter", "Hello Professor, could you write me a reference letter before 5 December?", "work"),
              ("Grant report deadline", "The interim report for your grant is due on 15 December.", "work"),
              ("Call for papers: Syntax Days 2027", "The call for papers is open until 20 January.", "bulk"),
              ("Your submission was received", "Thank you, your submission was received.", "auto")],
      projects=[("Grant interim report", "Hans Müller", "Waiting on them"), ("Paper with Alice Chen", "Alice Chen", "Active")],
      categories_wanted=["Students", "Reviews", "Grants"], tag_names=["student", "coauthor", "editor"]),
 dict(id="nonprofit", name="Lucía Navarro", lang="en", pack="nonprofit", phone_only=False, a11y=False,
      profile="Coordinator of a neighbourhood association. Volunteers, donors, events.",
      goals=["Answer the volunteers", "Thank people for donations", "Follow the events"],
      mailboxes=[("Association", "lucia@barrio-unido.example"), ("Donations", "donaciones@barrio-unido.example")],
      people=[("Diego Ramos", "diego.ramos@voluntario.example", "volunteer"), ("Elena Vidal", "elena.vidal@donante.example", "donor"),
              ("Pablo Ortega", "pablo@ayuntamiento-sur.example", "council"), ("Marina Cruz", "marina.cruz@voluntaria.example", "volunteer"),
              ("Raúl Castro", "raul@fundacion-sol.example", "donor")],
      topics=[("I would like to volunteer", "Hello Lucía, I would like to help at the Saturday meal. What do you need?", "work"),
              ("Donation for the garden", "Good morning, I would like to make a donation for the garden. How do I do it?", "work"),
              ("Permit for the street party", "We need the permit form before Friday.", "work"),
              ("Receipt for your donation", "Attached is the receipt for your donation. Thank you.", "work"),
              ("Neighbourhood newsletter", "This month's news.", "bulk"),
              ("Payment received", "We have received the payment.", "auto")],
      projects=[("Street party", "Pablo Ortega", "Active"), ("Donation campaign", "Raúl Castro", "Talking")],
      categories_wanted=["Volunteers", "Donors"], tag_names=["volunteer", "donor"]),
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


