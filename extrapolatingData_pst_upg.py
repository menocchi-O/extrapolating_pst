from curses import raw
from email import errors, header
import mailbox
import pypff
import pandas as pd
from datetime import datetime, timedelta
from bs4 import BeautifulSoup
import re
import chardet
import unicodedata
# import spacy

# nlp = spacy.load("it_core_news_sm") # or en_core_web_sm if English

DEBUG = True
MAX_DEBUG = 5   # limit number of emails to inspect
debug_counter = 0

# -----------------------------
# PST FILE
# -----------------------------

PST_PATH = "/mnt/c/Users/putHereThePathToYourPst.pst"

pst = pypff.file()
pst.open(PST_PATH)

root = pst.get_root_folder()

TARGET_FOLDERS = ["Posta in arrivo", "Posta in uscita"]

mailbox = None

main_folders = []
# find mailbox
for i in range(root.number_of_sub_folders):
    f = root.get_sub_folder(i)
    print("Top level: ",f.name)

    if "Livello superiore" in f.name:
        mailbox = f
        break
if not mailbox:
    raise Exception("Mailbox folder not found")
# find main_folders
for i in range(mailbox.number_of_sub_folders):
    folder = mailbox.get_sub_folder(i)
    print("Real folder:", folder.name)
    if folder.name in TARGET_FOLDERS:
        main_folders.append(folder)
# define keywords
KEYWORDS = [
    "inquiry", "enquiry",
    "offer", "richiesta d'offerta",
    "offert", "quotazione",
    "quotation", "rfq", "request", "rda"
]
SIGNATURE_PATTERNS = [
    "tel", "phone", "fax", "mob", "cell",
    "email", "@",
    "via", "street", "address", "rue",
    "www", "http", "piva", "partita iva",
    "v.le", "PEC", "srl", "s.r.l.",
]
SALUTATION_PATTERN = [
    "distinti", "saluti",
    "kind regards", "rergards",
    "cordialmente", "buona giornata",
    "informativa", "warning"
]
# collect messages
messages = []
def decode_body(body):
    if isinstance(body, str):
        return body
    detected = chardet.detect(body)
    encoding = detected["encoding"] or "utf-8"
    try:
        return body.decode(encoding)
    except:
        return body.decode("utf-8", errors="ignore")
def html_to_text(html):
    soup = BeautifulSoup(html, "html.parser")
    # remove scripts/style
    for tag in soup(["script", "style"]):
        tag.decompose()
    text = soup.get_text(separator="\n")
    return text
def process_folder(folder):
    global debug_counter

    for i in range(folder.number_of_sub_messages):
        msg = folder.get_sub_message(i)

        html_body = msg.html_body
        text_body = msg.plain_text_body
        # ---------------- RAW BODY ----------------
        if html_body:
            raw_body = decode_body(html_body)
            body = html_to_text(raw_body)
        elif text_body:
            raw_body = decode_body(text_body)
            body = raw_body
        else:
            raw_body = ""
        # ---------------- CLEANING ----------------
        # normalize newlines
        body = re.sub(r"\r\n|\r", "\n", body)
        body = re.sub(r"^(from|to|subject|cc|da|a):.*$", "", body, flags=re.MULTILINE | re.I)
        # normallize unicode
        body = normalize_text(body)

        subject = msg.subject or ""
        sender = get_sender_email(msg)
        sender_tokens = get_sender_tokens(sender)

        lines = [l.strip() for l in body.split("\n") if l.strip()]

        body_sentences = []

        # ---------------- FILTERING ----------------   
        for line in lines:
            # doc = nlp(line)
            # body_sentences.extend([s.text.strip() for s in doc.sents if s.text.strip()])
        #for sentence in body_sentences:
            is_end = is_ending_sentence(line)
            if is_end:
               break
            is_noise = is_noise_sentence(line, sender_tokens)
            if DEBUG:
                print(f"[LINE] {line}")
                print(f"   -> noise: {is_noise}")
            if not is_noise_sentence(line, sender_tokens):
                body_sentences.append(line)
        # fallback if everything removed
        if not body_sentences:
           body_sentences = lines[:5]
        # ---------------- DEBUG PRINT ----------------
        if DEBUG and debug_counter < MAX_DEBUG:
            print("\n" + "="*80)
            print("📧 NEW EMAIL DEBUG")
            print("="*80)

            print("\n--- SUBJECT ---")
            print(subject)

            print("\n--- SENDER ---")
            print(sender)

            print("\n--- SENDER TOKENS ---")
            print(sender_tokens)

            print("\n--- RAW BODY (first 500 chars) ---")
            print(raw_body[:500])

            print("\n--- CLEAN BODY (first 500 chars) ---")
            print(body[:500])

            print("\n--- LINES ---")
            for l in lines[:20]:
                print(f"> {l}")

            print("\n--- FINAL FILTERED ---")
            for l in body_sentences:
                print(f"✔ {l}")

            print("="*80 + "\n")

            input("Press ENTER to continue...")  # ⛔ PAUSE HERE

            debug_counter += 1
        date = msg.client_submit_time
        
        #skip unwanted emails
        if any(s in subject for s in [
            "Non recapitabile",
            "Letto",
            "Non letto",
            "Ricevuta di ritorno",
            "Read"
            ]):
            continue
        if subject.startswith(("R:", "Re:", "Antw:", "AW")):
            continue
        messages.append({
            "subject": subject,
            "sender": sender,
            "body": "\n".join(body_sentences),
            "date": date,
            "conversation": subject
        })
    input("Press enter to continue...")
def normalize_text(text):
    text = unicodedata.normalize("NFKC",text)
    return text
def get_sender_email(msg):
    
    # 2. headers
    headers = msg.transport_headers
    if headers:
        headers = decode_body(headers)

        # try multiple patterns
        patterns = [
            r"From:.*<(.+?)>",
            r"From:\s*([^\s]+@[^\s]+)"    
        ]
        for p in patterns:
            m = re.search(p, headers)
            if m:
                return m.group(1)

    #  3. fallback
    return msg.sender_name or ""
def get_sender_tokens(sender):
    sender = sender.lower()
    tokens = set()

    # split email
    if "@" in sender:
        name_part, domain = sender.split("@")
        # name tokens
        tokens.update(re.split(r"[._\-]", name_part))
        # full name
        tokens.add(name_part)
        # domain/company
        company = domain.split(".")[0]
        tokens.add(company)
    else:
        # fallback: split name
        tokens.update(sender.split())
    # remove very short tokens
    tokens = {t for t in tokens if len(t) >= 3}

    return tokens
def is_noise_sentence(sentence, sender_tokens):
    s = sentence.lower()
    # check sender tokens
    if any(token in s for token in sender_tokens):
        return True
    if any(p in s for p in SIGNATURE_PATTERNS):
        return True
    return False
def is_ending_sentence(sentence):
    s = sentence.lower()
    if any(w in s for w in SALUTATION_PATTERN):
        return True
    return False
# apply process folder
for folder in main_folders:
    process_folder(folder)

# -----------------------------
# Extract inquiry + quotation
# -----------------------------

rows = []
counter = 1

for msg in messages:
    sender = msg["sender"]
    subject = msg["subject"].lower()

    sender_domain = ""
    if "@" in sender:
       sender_domain = sender.split("@")[-1]
    
    is_external = sender != EMAIL and sender_domain != COMPANY_DOMAIN
    is_inquiry = any(k in subject for k in KEYWORDS)

    # -----------------------------
    # INQUIRY (what you care about)
    # -----------------------------

    if is_external and is_inquiry:

        rows.append({
            "ID": counter,
            "ConversationID": msg.get("conversation"),
            "InquiryFrom": sender,
            "InquirySubject": msg["subject"],
            "InquiryBody": msg["body"],
            "InquiryDate": msg["date"]
        })

        counter += 1

# for conv_id, msgs in threads.items():

#     msgs.sort(key=lambda x: x["date"])

#     inquiry = None
#     quotation = None

#     for i, msg in enumerate(msgs):

#         sender = msg["sender"]
#         subject = msg["subject"].lower()

#         sender_domain = ""
#         if "@" in sender:
#             sender_domain = sender.split("@")[-1]

#         if inquiry is None and sender != EMAIL and any(k in subject for k in KEYWORDS):
#             inquiry = msg
#             inquiry_index = i
#             continue

#         if inquiry and quotation is None and sender_domain == COMPANY_DOMAIN:
#             quotation = msg
#             last_company_index = i

#     if inquiry and quotation:
#             conversation_block = msgs[inquiry_index:last_company_index + 1]
#             thread_text = ""

#             for m in conversation_block:

#                 thread_text += f"\n--- {m['sender']} | {m['date']} ---\n"
#                 thread_text += m["body"][:3000]

#             rows.append({
#                 "ID": counter,
#                 "ConversationID": conv_id,
#                 "InquiryFrom": inquiry["sender"],
#                 "InquirySubject": inquiry["subject"],
#                 "InquiryBody": thread_text[:5000],
#                 "InquiryDate": inquiry["date"],
#                 "QuotationSubject": quotation["subject"],
#                 "QuotationDate": quotation["date"]
#             })

#             counter += 1

#     elif inquiry:
        
#             rows.append({
#                 "ID": counter,
#                 "ConversationID": conv_id,
#                 "InquiryFrom": inquiry["sender"],
#                 "InquirySubject": inquiry["subject"],
#                 "InquiryBody": inquiry["body"],
#                 "InquiryDate": inquiry["date"]
#             })

#             counter += 1

# -----------------------------
# Export CSV
# -----------------------------

df = pd.DataFrame(rows)

df.to_csv("inquiry_quotation_pairs.csv", sep=";", index=False)

print("Export completed.")