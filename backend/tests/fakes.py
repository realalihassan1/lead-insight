"""
Test doubles for EXTERNAL services only.

The application code under test is the real code: real FastAPI routes,
real SQLite, real WebsiteScraper (over HTTP to a local site), real
scoring/proposal engine, real pandas/openpyxl export and real smtplib
(talking to a local SMTP sink). Only these externals are replaced:

* Foursquare Places API  -> fixture JSON (requests.get patched for that host)
* Prospect websites      -> local HTTP server
* Gemini                 -> FakeGemini with deterministic JSON
* SMTP provider          -> SMTPSink (local, records messages)
"""

import base64
import json
import re
import socket
import socketserver
import sys
import threading
import types
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def ensure_genai_importable():
    """If google-genai isn't installed, register a stub so imports work."""
    try:
        import google.genai  # noqa: F401
    except Exception:
        g = sys.modules.get("google") or types.ModuleType("google")
        genai = types.ModuleType("google.genai")

        class Client:  # pragma: no cover
            def __init__(self, *a, **k):
                raise RuntimeError("google-genai not installed")

        genai.Client = Client
        g.genai = genai
        sys.modules["google"] = g
        sys.modules["google.genai"] = genai


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


# ------------------------------------------------------------------
# Local prospect websites
# ------------------------------------------------------------------

SITES = {
    # Deck builder with a valid email on /contact -> should QUALIFY
    "/acme": {
        "/": "<html><body><h1>Acme Deck Design</h1><h2>Deck design and deck builder services</h2></body></html>",
        "/contact": '<html><body><p>Email us: <a href="mailto:hello@acmedecks.test">hello@acmedecks.test</a> or call (912) 555-0100</p></body></html>',
        "/services": "<html><body><h2>Composite deck</h2><h3>Deck railing</h3></body></html>",
    },
    # Second deck builder -> should QUALIFY
    "/bayside": {
        "/": "<html><body><h1>Bayside Deck Design Co</h1><h2>Outdoor deck design</h2><p>info@baysidedeck.test</p></body></html>",
    },
    # No email anywhere -> cannot qualify
    "/noemail": {
        "/": "<html><body><h1>Quiet Builders</h1><p>Deck design by appointment</p></body></html>",
    },
    # ---- Website-Based Smart Outreach ----
    # 1. Relevant architecture firm with a detailed website
    "/northwind": {
        "/": ("<html><head><title>Northwind Architects | Austin, Texas</title>"
              '<meta name="description" content="Residential and commercial architecture studio in Austin."></head>'
              "<body><nav><a href='/about-us'>About</a> <a href='/our-services'>Services</a> <a href='/contact'>Contact</a></nav>"
              "<h1>Northwind Architects</h1><h2>Custom homes, multi-family and tenant improvements</h2>"
              "<p>We design custom homes and multi-family buildings for developers and private clients across Central Texas.</p>"
              "<script>var tracking = 'ignore me';</script></body></html>"),
        "/about-us": ("<html><body><h1>About our studio</h1><p>Our team of six architects handles schematic design, "
                      "design development and permit sets. During busy seasons we partner with outside drafters "
                      "to keep construction documents on schedule.</p></body></html>"),
        "/our-services": ("<html><body><h2>Services</h2><ul><li>Schematic design</li><li>Construction documents</li>"
                          "<li>Tenant improvement planning</li></ul></body></html>"),
        "/contact": '<html><body><p>Write to <a href="mailto:studio@northwind.test">studio@northwind.test</a></p></body></html>',
    },
    # 2. Construction business that may need drafting support
    "/summit": {
        "/": ("<html><head><title>Summit Builders - General Contractor</title></head><body>"
              "<h1>Summit Builders</h1><h2>General contractor for custom homes, remodeling and additions</h2>"
              "<p>Family-owned general contractor building custom homes, kitchen remodels and room additions in Columbus, Ohio. "
              "We manage every project from permits to final walkthrough.</p>"
              "<p>Contact our estimating team: projects@summitbuilders.test</p></body></html>"),
    },
    # 3. Business whose services don't fit
    "/bakery": {
        "/": ("<html><head><title>Sweet Crumb Bakery</title></head><body><h1>Sweet Crumb Bakery</h1>"
              "<h2>Fresh bread, cupcakes and wedding cakes</h2>"
              "<p>We bake fresh sourdough bread, cupcakes and custom wedding cakes every morning in downtown Portland. "
              "Order online for pickup, or visit our cafe for coffee and pastries. Open Tuesday to Sunday.</p>"
              "<p>hello@sweetcrumb.test</p></body></html>"),
    },
    # 5. Insufficient information
    "/sparse": {"/": "<html><head><title>Coming soon</title></head><body><h1>Coming soon</h1></body></html>"},
    # AI invents quotes that are not on this site -> must be rejected
    "/lagoon": {
        "/": ("<html><head><title>Blue Lagoon Pools</title></head><body><h1>Blue Lagoon Pools</h1>"
              "<p>Blue Lagoon Pools builds residential swimming pools and spas. We also repair pool equipment, "
              "replace liners and handle weekly pool cleaning for homeowners in Tampa Bay.</p>"
              "<p>Every new pool comes with a two-year workmanship warranty and a free first season of water testing. "
              "Call us for a free in-home consultation.</p></body></html>"),
    },
}


def _handler_for(pages):
    class _SiteHandler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            path = self.path.split("?")[0].rstrip("/") or "/"
            if path in pages:
                body = pages[path].encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(404)
            self.end_headers()

    return _SiteHandler


def start_sites():
    """One local web server per prospect site (the scraper looks for
    /about, /contact, /team, /services at the site root)."""
    bases = {}
    servers = []
    for name, pages in SITES.items():
        port = free_port()
        srv = ThreadingHTTPServer(("127.0.0.1", port), _handler_for(pages))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        servers.append(srv)
        bases[name.strip("/")] = f"http://127.0.0.1:{port}"
    return servers, bases


# ------------------------------------------------------------------
# Foursquare fixture
# ------------------------------------------------------------------

def foursquare_places(sites):
    return [
        {
            "fsq_place_id": "1",
            "name": "Acme Deck Design",
            "categories": [{"name": "Deck Builder"}],
            "latitude": 32.0809,
            "longitude": -81.0912,
            "location": {"formatted_address": "1 Bay St, Savannah, GA 31401", "locality": "Savannah", "region": "Georgia", "country": "US", "postcode": "31401"},
            "tel": "(912) 555-0100",
            "website": sites["acme"],
        },
        {
            "fsq_place_id": "2",
            "name": "Bayside Deck Design Co",
            "categories": [{"name": "Deck Builder"}],
            "latitude": 32.0791,
            "longitude": -81.0882,
            "location": {"address": "2 River St", "locality": "Savannah", "region": "Georgia", "country": "US", "postcode": "31401"},
            "website": sites["bayside"],
        },
        {
            "fsq_place_id": "3",
            "name": "Quiet Builders",
            "categories": [{"name": "Contractor"}],
            "location": {"locality": "Pooler", "region": "Georgia", "country": "US"},
            "website": sites["noemail"],
        },
        # The same Foursquare place returned twice (as happens when
        # neighbouring search regions overlap) -> merged by provider id.
        # (Sharing a website alone never merges two places.)
        {
            "fsq_place_id": "1",
            "name": "Acme Deck Design (dup)",
            "categories": [{"name": "Deck Builder"}],
            "location": {"locality": "Savannah", "region": "Georgia"},
            "website": sites["acme"],
        },
    ]


class FakeResponse:
    def __init__(self, status, payload):
        self.status_code = status
        self._payload = payload
        self.text = json.dumps(payload)

    def json(self):
        return self._payload


def patch_foursquare(sites, calls=None):
    """Patch requests.get only for the Foursquare host."""
    import providers.foursquare_provider as fp

    real_get = fp.requests.get

    def fake_get(url, headers=None, params=None, timeout=None, **kw):
        if "places-api.foursquare.com" in url:
            if calls is not None:
                calls.append({"url": url, "headers": headers, "params": params})
            if (params or {}).get("query") == "__fail__":
                return FakeResponse(401, {"message": "Invalid API key"})
            limit = int((params or {}).get("limit", 50))
            offset = int((params or {}).get("offset", 0))
            rows = foursquare_places(sites)[offset:offset + limit]
            if offset == 0 and limit == 50:
                rows = foursquare_places(sites)
            return FakeResponse(200, {"results": rows})
        return real_get(url, headers=headers, params=params, timeout=timeout, **kw)

    fp.requests = types.SimpleNamespace(get=fake_get, RequestException=fp.requests.RequestException)


# ------------------------------------------------------------------
# Gemini
# ------------------------------------------------------------------

class FakeGemini:
    calls = []

    def __init__(self):
        pass

    def generate(self, prompt):
        FakeGemini.calls.append(prompt)
        if prompt.startswith("You are ONEXA's Business Research Intelligence Engine."):
            return json.dumps(_business_research_answer(prompt))
        if prompt.startswith("You are ONEXA Prompt 2."):
            return json.dumps(_business_opportunity_answer(prompt))
        if prompt.startswith("You are ONEXA Prompt 3."):
            return json.dumps(_prospect_assessment_answer(prompt))
        if prompt.startswith("TASK: WEBSITE_RELEVANCE"):
            return json.dumps(_relevance_answer(prompt))
        if "REGENERATE ONLY THE SUBJECT LINE" in prompt:
            return json.dumps({"subject": "A fresh subject line"})
        if "MANUAL_ASSUME_TEST" in prompt:
            return json.dumps({"subject": "Hello", "body": "Hi there,\n\nI came across your website and loved your recent projects."})
        if "GUARANTEE_TEST" in prompt:
            return json.dumps({"subject": "Permits", "body": "Hi there,\n\nWe guarantee permit approval on every set."})
        if prompt.startswith("Return JSON only"):
            return json.dumps({
                "relevant": False,
                "services": [],
                "personalization": "",
                "possible_pain_point": "",
                "reason": "No supported ONEXA use case was identified in the supplied details.",
                "proposal_id": None,
                "prospect_fit": "uncertain",
            })
        # email generation
        return "```json\n" + json.dumps({
            "subject": "Deck permit drawings support",
            "body": "Hi team,\n\nWe help deck builders with permit-ready drawings.\n\nWould a quick call make sense?\n\nBest regards,\nSomeone Else",
        }) + "\n```"


def _relevance_answer(prompt):
    """Deterministic relevance decisions per fake website (quotes copied from SITES)."""
    content = prompt.split("WEBSITE CONTENT", 1)[1]
    if "Northwind Architects" in content:
        return {
            "decision": "relevant", "confidence": "high", "company_name": "Northwind Architects",
            "business_type": "Architecture studio", "services_offered": ["Schematic design", "Construction documents"],
            "target_customers": "Developers and private clients", "project_types": ["Custom homes", "Multi-family buildings"],
            "explanation": "The website documents a public contact route; the internal inquiry process is unknown.",
            "evidence": [
                {"quote": "During busy seasons we partner with outside drafters", "url": "/about-us"},
                {"quote": "We design custom homes and multi-family buildings", "url": "/"},
            ],
            "recommended_service_id": "1", "secondary_service_id": "",
            "service_fit_reason": "Explore whether the documented contact flow has a supported customer-assistance requirement; no need is assumed.",
            "prospect_fit": "partner", "missing_information": "",
        }
    if "Summit Builders" in content:
        return {
            "decision": "relevant", "confidence": "high", "company_name": "Summit Builders",
            "business_type": "General contractor", "services_offered": ["Custom homes", "Kitchen remodels", "Room additions"],
            "target_customers": "Homeowners", "project_types": ["Room additions"],
            "explanation": "The company describes its services; no internal software requirement is documented.",
            "evidence": [{"quote": "building custom homes, kitchen remodels and room additions", "url": "/"},
                         {"quote": "We manage every project from permits to final walkthrough", "url": "/"}],
            "recommended_service_id": "3", "service_fit_reason": "The supplied details support asking whether a business application requirement exists; no need is assumed.",
            "prospect_fit": "customer",
        }
    if "Sweet Crumb Bakery" in content:
        return {
            "decision": "not_relevant", "confidence": "high", "company_name": "Sweet Crumb Bakery",
            "business_type": "Bakery", "services_offered": ["Sourdough bread", "Wedding cakes"],
            "explanation": "A bakery and cafe with no construction or design work.",
            "evidence": [{"quote": "We bake fresh sourdough bread, cupcakes and custom wedding cakes", "url": "/"}],
            "recommended_service_id": None, "prospect_fit": "uncertain",
        }
    if "Blue Lagoon Pools" in content:
        return {
            "decision": "relevant", "confidence": "high", "company_name": "Blue Lagoon Pools",
            "services_offered": ["Commercial skyscraper engineering", "Swimming pools"],
            "explanation": "Invented.",
            "evidence": [{"quote": "We are looking for an outsourced drafting partner today", "url": "/"},
                         {"quote": "Our 40 architects design hotels nationwide", "url": "/"}],
            "recommended_service_id": "999", "prospect_fit": "customer",
        }
    if "composite decks in Dayton" in content:  # sparse site + team member's notes
        return {
            "decision": "relevant", "confidence": "medium", "company_name": "Coming soon",
            "explanation": "The team member says they build decks.",
            "evidence": [{"quote": "They build composite decks in Dayton", "url": "team-notes"}],
            "recommended_service_id": "3", "prospect_fit": "customer",
        }
    return {"decision": "insufficient_information", "evidence": []}


def _business_research_answer(prompt):
    """Return schema-valid staged research for the local prospect websites."""
    urls = re.findall(r"SOURCE URL: (https?://[^\s]+)", prompt)
    pages_text = prompt.split("WEBSITE PAGES AND THEIR SOURCE URLS:", 1)[-1]
    if "Northwind Architects" in pages_text:
        name, industry, desc = "Northwind Architects", "Architecture", "Architecture studio serving developers and private clients."
        services, customers, area = ["Schematic design", "Construction documents"], ["Developers", "Private clients"], ["Central Texas"]
        evidence = [{"finding": "During busy seasons we partner with outside drafters to keep construction documents on schedule.",
                     "source": next((u for u in urls if u.endswith("/about-us")), urls[0] if urls else ""), "evidence_type": "verified_fact"}]
        confidence, complete = "high", True
    elif "Summit Builders" in pages_text:
        name, industry, desc = "Summit Builders", "General contractor", "Family-owned contractor building and remodeling homes."
        services, customers, area = ["Custom homes", "Kitchen remodels", "Room additions"], ["Homeowners"], ["Columbus, Ohio"]
        evidence = [{"finding": "We manage every project from permits to final walkthrough.",
                     "source": next((u for u in urls if u.endswith("/")), urls[0] if urls else ""), "evidence_type": "verified_fact"}]
        confidence, complete = "high", True
    elif "Sweet Crumb Bakery" in pages_text:
        name, industry, desc = "Sweet Crumb Bakery", "Bakery", "Bakery and cafe offering baked goods and pickup orders."
        services, customers, area = ["Bread", "Cupcakes", "Wedding cakes"], ["Local customers"], ["Portland"]
        evidence = [{"finding": "We bake fresh sourdough bread, cupcakes and custom wedding cakes every morning in downtown Portland.",
                     "source": next((u for u in urls if u.endswith("/")), urls[0] if urls else ""), "evidence_type": "verified_fact"}]
        confidence, complete = "high", True
    elif "Blue Lagoon Pools" in pages_text:
        name, industry, desc = "Blue Lagoon Pools", "Pool contractor", "Residential pool construction and maintenance."
        services, customers, area = ["Pool construction", "Pool repairs", "Pool cleaning"], ["Homeowners"], ["Tampa Bay"]
        evidence = [{"finding": "Blue Lagoon Pools builds residential swimming pools and spas.",
                     "source": next((u for u in urls if u.endswith("/")), urls[0] if urls else ""), "evidence_type": "verified_fact"}]
        confidence, complete = "high", True
    elif "composite decks in Dayton" in prompt:
        name, industry, desc = "Dayton Composite Decks", "Deck builder", "User-provided details describe a composite deck builder in Dayton."
        services, customers, area = ["Composite deck construction"], [], ["Dayton"]
        evidence = [{"finding": "They build composite decks in Dayton, Ohio.", "source": "User-provided notes", "evidence_type": "reasonable_possibility"}]
        confidence, complete = "medium", True
    else:
        name, industry, desc = "", "", ""
        services, customers, area, evidence = [], [], [], []
        confidence, complete = "low", False
    status = "available" if urls else "unknown"
    if "page_content_reachable=False" in prompt or "Reachable: False" in prompt:
        status = "inaccessible" if urls else "unavailable"
    return {
        "business_identity": {"business_name": name, "industry": industry, "business_model": "Service provider" if complete else "",
                              "location": area[0] if area else "", "website_status": status},
        "business_understanding": {"description": desc, "main_services": services, "target_customers": customers, "service_area": area},
        "digital_presence": {"website_url": urls[0] if urls else "", "website_features": [],
                             "customer_interaction_features": [], "observed_limitations": []},
        "technology_research": {"observable_processes": [], "potential_technology_opportunities": [], "unknown_information": [] if complete else ["Business details are limited."]},
        "evidence": evidence,
        "research_quality": {"confidence": confidence, "missing_information": [] if complete else ["Business identity and industry could not be verified."],
                             "research_complete": complete},
    }


def _business_opportunity_answer(prompt):
    no_website = "Prompt 1 website_status=unavailable" in prompt
    inaccessible = "Prompt 1 website_status=inaccessible" in prompt
    kind = "website_digital" if "Evaluate the official website" in prompt else "automation"
    complete_research = '"research_complete": true' in prompt
    status = "complete" if complete_research and not inaccessible else "incomplete"
    opportunities = []
    if status == "complete" and kind == "automation" and any(name in prompt for name in ("Northwind Architects", "Summit Builders", "Dayton Composite Decks")):
        name = ("Customer support workflow" if "Northwind Architects" in prompt else
                "Business application requirement" if "Summit Builders" in prompt else "Business software goal")
        basis = "The supplied business evidence identifies services and a public way to contact the company; no specific internal workflow is verified."
        finding = ("We manage every project from permits to final walkthrough."
                   if "Summit Builders" in prompt else
                   "During busy seasons we partner with outside drafters to keep construction documents on schedule."
                   if "Northwind Architects" in prompt else
                   "They build composite decks in Dayton, Ohio.")
        opportunities = [{"opportunity": name, "basis": basis,
                         "evidence": [{"finding": finding,
                                        "source": "Prompt 1 research", "evidence_type": "reasonable_possibility"}]}]
    if status == "complete" and kind == "website_digital" and "Northwind Architects" in prompt:
        opportunities = [{"opportunity": "Customer support workflow", "basis": "The public website provides a contact route; the inquiry process is unknown.",
                          "evidence": [{"finding": "The intake process is not described in the supplied pages.",
                                       "source": "Prompt 1 research", "evidence_type": "reasonable_possibility"}]}]
    unknowns = ["No official website was supplied for review."] if no_website else []
    if inaccessible:
        unknowns.append("The supplied website could not be reached.")
    return {"assessment_status": status, "observable_features": [], "opportunities": opportunities,
            "limitations": [], "unknowns": unknowns}


def _prospect_assessment_answer(prompt):
    decoder = json.JSONDecoder()
    research_marker = "PROMPT 1 BUSINESS RESEARCH (single source of business facts):"
    opp_marker = "PROMPT 2 INDEPENDENT OPPORTUNITY ASSESSMENTS:"
    research_start = prompt.index(research_marker) + len(research_marker)
    research, _ = decoder.raw_decode(prompt[research_start:].lstrip())
    opp_start = prompt.index(opp_marker) + len(opp_marker)
    opportunities, _ = decoder.raw_decode(prompt[opp_start:].lstrip())
    name = research.get("business_identity", {}).get("business_name")
    p2_items = [(kind, item) for kind, section in opportunities.items()
                for item in section.get("opportunities", [])]
    if not research.get("research_quality", {}).get("research_complete") or not name:
        suitability, selected, decisions, evidence = "needs_review", [], [], []
    elif research.get("business_identity", {}).get("industry") == "Bakery":
        suitability, selected, decisions, evidence = "not_suitable", [], [], []
    elif p2_items:
        kind, item = p2_items[0]
        suitability = "suitable"
        sid = "1" if item["opportunity"] == "Customer support workflow" else "3"
        evidence = [{"finding": item["basis"], "source": "Prompt 2 " + kind, "evidence_type": "reasonable_possibility"}]
        decisions = [{"opportunity": item["opportunity"], "score": 76, "decision": "pursue", "evidence": evidence}]
        selected = [{"service_id": sid, "reason": "Matches the supported project opportunity.",
                     "supporting_opportunities": [item["opportunity"]]}]
    else:
        suitability, selected, decisions, evidence = "not_suitable", [], [], []
    return {"prospect_suitability": suitability, "suitability_score": 76 if suitability == "suitable" else 20,
            "rationale": "Assessment based on the supplied research and opportunity evidence.",
            "opportunity_assessments": decisions, "selected_services": selected, "unknowns": [],
            "decision_evidence": evidence, "research_complete": True}


def patch_gemini():
    import outreach
    import pipeline
    pipeline.GeminiClient = FakeGemini
    outreach.GeminiClient = FakeGemini


# ------------------------------------------------------------------
# SMTP sink (no TLS) — records every message it receives
# ------------------------------------------------------------------

class SMTPSink:
    def __init__(self):
        self.messages = []
        self.logins = []
        self.connections = 0
        sink = self

        class Handler(socketserver.StreamRequestHandler):
            def w(self, line):
                self.wfile.write((line + "\r\n").encode())

            def handle(self):
                sink.connections += 1
                self.w("220 sink ESMTP")
                mail_from, rcpts, data_mode, buf = None, [], False, []
                while True:
                    raw = self.rfile.readline()
                    if not raw:
                        return
                    line = raw.decode("utf-8", "replace").rstrip("\r\n")
                    if data_mode:
                        if line == ".":
                            sink.messages.append({"from": mail_from, "to": rcpts, "data": "\n".join(buf)})
                            data_mode, buf, rcpts = False, [], []
                            self.w("250 OK queued")
                        else:
                            buf.append(line[1:] if line.startswith("..") else line)
                        continue
                    cmd = line.split(" ")[0].upper()
                    if cmd in ("EHLO", "HELO"):
                        self.wfile.write(b"250-sink\r\n250-AUTH PLAIN LOGIN\r\n250 8BITMIME\r\n")
                    elif cmd == "AUTH":
                        parts = line.split(" ")
                        if parts[1].upper() == "PLAIN":
                            cred = parts[2] if len(parts) > 2 else ""
                            if not cred:
                                self.w("334 ")
                                cred = self.rfile.readline().decode().strip()
                            sink.logins.append(base64.b64decode(cred).split(b"\x00")[1].decode())
                            self.w("235 Authentication successful")
                        else:
                            self.w("334 VXNlcm5hbWU6")
                            user = base64.b64decode(self.rfile.readline().strip()).decode()
                            self.w("334 UGFzc3dvcmQ6")
                            self.rfile.readline()
                            sink.logins.append(user)
                            self.w("235 Authentication successful")
                    elif cmd == "MAIL":
                        mail_from = line[10:].strip("<> ")
                        self.w("250 OK")
                    elif cmd == "RCPT":
                        rcpt = line[8:].strip("<> ")
                        if "bounce" in rcpt:  # simulates a refused recipient
                            self.w("550 5.1.1 No such user")
                            continue
                        rcpts.append(rcpt)
                        self.w("250 OK")
                    elif cmd == "DATA":
                        data_mode = True
                        self.w("354 End data with <CR><LF>.<CR><LF>")
                    elif cmd in ("RSET", "NOOP"):
                        self.w("250 OK")
                    elif cmd == "QUIT":
                        self.w("221 Bye")
                        return
                    else:
                        self.w("502 Not implemented")

        self.port = free_port()
        self.server = socketserver.ThreadingTCPServer(("127.0.0.1", self.port), Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
