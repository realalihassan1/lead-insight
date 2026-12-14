"""ONEXA service catalog, service keyword autocomplete, and location data."""

import json
import os
import re

COUNTIES_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "counties.json")

try:
    with open(COUNTIES_FILE, "r", encoding="utf-8") as f:
        COUNTIES_BY_STATE = json.load(f)
    COUNTIES_ERROR = ""
except Exception as exc:  # surfaced through /api/locations/states
    COUNTIES_BY_STATE = {}
    COUNTIES_ERROR = f"Could not load counties.json: {exc}"

CANADIAN_PROVINCES = [
    ("Alberta", "AB"), ("British Columbia", "BC"), ("Manitoba", "MB"),
    ("New Brunswick", "NB"), ("Newfoundland and Labrador", "NL"),
    ("Nova Scotia", "NS"), ("Ontario", "ON"), ("Prince Edward Island", "PE"),
    ("Quebec", "QC"), ("Saskatchewan", "SK"),
]

UAE_EMIRATES = [
    ("Abu Dhabi", "AZ"), ("Dubai", "DU"), ("Sharjah", "SH"), ("Ajman", "AJ"),
    ("Umm Al Quwain", "UQ"), ("Ras Al Khaimah", "RK"), ("Fujairah", "FU"),
]

PAKISTAN_REGIONS = [
    ("Punjab", "PB"), ("Sindh", "SD"), ("Khyber Pakhtunkhwa", "KP"),
    ("Balochistan", "BA"), ("Islamabad Capital Territory", "ICT"),
    ("Gilgit-Baltistan", "GB"), ("Azad Jammu and Kashmir", "AJK"),
]

OFFICIAL_SERVICES = [
    "AI Agents & Intelligent Automation",
    "Business Process Automation",
    "Custom Software Development",
    "Web Development & Full-Stack Development",
    "AI-Powered Business Solutions",
]

SERVICE_KNOWLEDGE = {
    "AI Agents & Intelligent Automation": ["AI agent", "AI assistant", "customer inquiry", "LLM application", "AI integration"],
    "Business Process Automation": ["workflow automation", "repetitive task", "CRM automation", "email automation", "API integration", "data processing"],
    "Custom Software Development": ["business application", "REST API", "backend development", "internal tool", "database application", "software integration"],
    "Web Development & Full-Stack Development": ["business website", "web application", "website redesign", "frontend", "backend", "full-stack", "responsive website"],
    "AI-Powered Business Solutions": ["AI-powered CRM", "document processing", "RAG application", "data-driven AI", "intelligent business tool", "AI integration"],
}


def get_counties(state_name):
    return COUNTIES_BY_STATE.get(state_name, []) if state_name else []


def normalize_search_text(text):
    text = str(text or "").lower().strip().replace("-", " ").replace("/", " ")
    text = re.sub(r"[^a-z0-9\s]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def get_matching_services(query):
    query = normalize_search_text(query)
    if not query:
        return []
    query_words = query.split()
    results = []
    for service in OFFICIAL_SERVICES:
        service_normalized = normalize_search_text(service)
        knowledge_items = [normalize_search_text(x) for x in SERVICE_KNOWLEDGE.get(service, [])]
        score = 1000 if query == service_normalized else 0
        if service_normalized.startswith(query):
            score += 500
        if query in service_normalized:
            score += 300
        for word in query_words:
            if len(word) < 4:
                continue
            if word in service_normalized:
                score += 150
            for item in knowledge_items:
                if word in item:
                    score += 25
                if item in query:
                    score += 100
        if score:
            results.append((score, service))
    results.sort(key=lambda item: (-item[0], item[1]))
    return [service for _, service in results[:10]]
