"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { DataTable } from "@/components/DataTable";
import { LeadDrawer, leadColumns } from "@/components/leads";
import { StatsRow } from "@/components/shell";
import { Alert, Button, Card, Field, inputCls, PageHeader } from "@/components/ui";
import { useAppState } from "@/lib/app-state";
import { api, ApiError } from "@/lib/api";
import type { Lead, SearchResult } from "@/lib/types";

export default function SearchView() {
  const { criteria, setCriteria, refreshStats, bumpData } = useAppState();
  const [states, setStates] = useState<string[]>([]);
  const [provinces, setProvinces] = useState<Array<{ name: string; code: string }>>([]);
  const [emirates, setEmirates] = useState<Array<{ name: string; code: string }>>([]);
  const [pakistanRegions, setPakistanRegions] = useState<Array<{ name: string; code: string }>>([]);
  const [counties, setCounties] = useState<string[]>([]);
  const [suggestions, setSuggestions] = useState<string[]>([]);
  const [loadErr, setLoadErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [warning, setWarning] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<SearchResult | null>(null);
  const [detail, setDetail] = useState<Lead | null>(null);

  useEffect(() => {
    api
      .states()
      .then((r) => {
        setStates(r.states);
        if (r.error) setLoadErr(r.error);
      })
      .catch((e) => setLoadErr(e instanceof ApiError ? e.message : String(e)));
  }, []);

  useEffect(() => {
    api.provinces().then((r) => setProvinces(r.provinces)).catch(() => setProvinces([]));
  }, []);

  useEffect(() => {
    api.uaeProvinces().then((r) => setEmirates(r.provinces)).catch(() => setEmirates([]));
  }, []);

  useEffect(() => {
    api.pakistanRegions().then((r) => setPakistanRegions(r.provinces)).catch(() => setPakistanRegions([]));
  }, []);

  useEffect(() => {
    if (!criteria.state) {
      setCounties([]);
      return;
    }
    api
      .counties(criteria.state)
      .then((r) => setCounties(r.counties))
      .catch((e) => setLoadErr(e instanceof ApiError ? e.message : String(e)));
  }, [criteria.state]);

  // "Related official services" autocomplete (original get_matching_services)
  useEffect(() => {
    const q = criteria.keyword.trim();
    if (!q) {
      setSuggestions([]);
      return;
    }
    const t = setTimeout(() => {
      api
        .suggestServices(q)
        .then((r) => setSuggestions(r.suggestions))
        .catch(() => setSuggestions([]));
    }, 200);
    return () => clearTimeout(t);
  }, [criteria.keyword]);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setWarning(null);
    setError(null);

    // Same checks and messages as the Streamlit FIND BUSINESSES button.
    if (!criteria.keyword.trim()) return setWarning("Please enter a business keyword.");
    if (!criteria.state) return setWarning(criteria.country === "Pakistan" ? "Please select a Province / Administrative Region." : criteria.country === "Canada" ? "Please select a Province." : criteria.country === "United Arab Emirates" ? "Please select a Province." : "Please select a U.S. State.");
    if (!["Canada", "United Arab Emirates", "Pakistan"].includes(criteria.country) && !criteria.county) return setWarning("Please select a County.");

    setBusy(true);
    try {
      const r = await api.searchBusinesses({ ...criteria, limit: criteria.quantity_enabled ? Number(criteria.limit) || 50 : undefined, quantity_enabled: !!criteria.quantity_enabled });
      setResult(r);
      await refreshStats();
      bumpData();
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : String(err);
      setError(err instanceof ApiError && err.status === 409 ? `${msg} (${err.activeJob?.type ?? "job"} in progress)` : msg);
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <PageHeader
        title="Find Businesses"
              description="Searches configured business sources, merges matching places, and saves results."
      />
      <StatsRow />

      <div className="mt-6 grid gap-6 xl:grid-cols-[380px_1fr]">
        <Card title="Search">
          {loadErr && (
            <div className="mb-4">
              <Alert tone="error">{loadErr}</Alert>
            </div>
          )}
          <form className="space-y-4" onSubmit={submit} noValidate>
            <Field label="Service / Keyword" htmlFor="keyword">
              <input
                id="keyword"
                className={inputCls}
                placeholder="Type a business, workflow, software need, or ONEXA service..."
                value={criteria.keyword}
                onChange={(e) => setCriteria({ keyword: e.target.value })}
                autoComplete="off"
              />
              {criteria.keyword.trim() && (
                <div className="mt-2">
                  {suggestions.length > 0 ? (
                    <>
                      <p className="mb-1 text-xs text-slate-500">Related ONEXA service categories:</p>
                      <div className="flex flex-wrap gap-1.5" data-testid="suggestions">
                        {suggestions.map((s) => (
                          <button
                            type="button"
                            key={s}
                            onClick={() => setCriteria({ keyword: s })}
                            className="rounded-full bg-brand-50 px-2.5 py-1 text-xs font-medium text-brand-700 ring-1 ring-inset ring-brand-100 hover:bg-brand-100"
                          >
                            ➜ {s}
                          </button>
                        ))}
                      </div>
                    </>
                  ) : (
                    <p className="text-xs text-slate-500">No related official service found.</p>
                  )}
                </div>
              )}
            </Field>

            <Field label="Country" htmlFor="country">
              <select id="country" className={inputCls} value={criteria.country} onChange={(e) => setCriteria({ country: e.target.value, state: "", province: "", emirate: "", administrative_region: "", district: "", county: "", city: "" })}>
                <option value="United States">United States</option>
                <option value="Canada">Canada</option>
                <option value="United Arab Emirates">United Arab Emirates (AE)</option>
                <option value="Pakistan">Pakistan (PK)</option>
              </select>
            </Field>

            <Field label={criteria.country === "Pakistan" ? "Province / Administrative Region" : criteria.country === "Canada" || criteria.country === "United Arab Emirates" ? "Province" : "State"} htmlFor={criteria.country === "Canada" ? "province" : criteria.country === "United Arab Emirates" ? "emirate" : criteria.country === "Pakistan" ? "administrative-region" : "state"}>
              <select
                id={criteria.country === "Canada" ? "province" : criteria.country === "United Arab Emirates" ? "emirate" : criteria.country === "Pakistan" ? "administrative-region" : "state"}
                className={inputCls}
                value={criteria.state}
                onChange={(e) => setCriteria({ state: e.target.value, province: criteria.country === "Canada" ? e.target.value : "", emirate: criteria.country === "United Arab Emirates" ? e.target.value : "", administrative_region: criteria.country === "Pakistan" ? e.target.value : "", county: "" })}
              >
                <option value="">{criteria.country === "Pakistan" ? "Select a Province / Administrative Region" : criteria.country === "Canada" || criteria.country === "United Arab Emirates" ? "Select a Province" : "Select a State"}</option>
                {(criteria.country === "Canada" ? provinces : criteria.country === "United Arab Emirates" ? emirates : criteria.country === "Pakistan" ? pakistanRegions : states).map((entry) => {
                  const option = typeof entry === "string" ? { value: entry, label: entry } : { value: entry.name, label: `${entry.name} (${entry.code})` };
                  return (
                    <option key={option.value} value={option.value}>
                      {option.label}
                    </option>
                  );
                })}
              </select>
            </Field>

            {!(["Canada", "United Arab Emirates", "Pakistan"].includes(criteria.country)) && <Field label="County" htmlFor="county">
              <select
                id="county"
                className={inputCls}
                value={criteria.county}
                disabled={!criteria.state}
                onChange={(e) => setCriteria({ county: e.target.value })}
              >
                <option value="">{criteria.state ? "Select a County" : "Select a State First"}</option>
                {counties.map((c) => (
                  <option key={c} value={c}>
                    {c}
                  </option>
                ))}
              </select>
            </Field>}

            {criteria.country === "Pakistan" && <Field label="City (Optional)" htmlFor="city">
              <input id="city" className={inputCls} placeholder="e.g. Savannah" value={criteria.city} onChange={(e) => setCriteria({ city: e.target.value })} />
            </Field>}

            {criteria.country === "Pakistan" && <Field label="District / Area (Optional)" htmlFor="district">
              <input id="district" className={inputCls} value={criteria.district || ""} onChange={(e) => setCriteria({ district: e.target.value })} />
            </Field>}


            <Field label={criteria.country === "Canada" || criteria.country === "Pakistan" ? "Postal Code" : "ZIP Code"} htmlFor="zip">
              <input id="zip" className={inputCls} placeholder={criteria.country === "Canada" ? "e.g. M5V 2T6" : criteria.country === "Pakistan" ? "e.g. 54000" : ""} value={criteria.zip_code} onChange={(e) => setCriteria({ zip_code: e.target.value })} />
            </Field>

            <label className="flex items-center gap-2 text-sm text-slate-700">
              <input type="checkbox" checked={!!criteria.quantity_enabled} onChange={(e) => setCriteria({ quantity_enabled: e.target.checked })} />
              Set a maximum number of businesses
            </label>
            {criteria.quantity_enabled && <Field label="Maximum businesses" htmlFor="limit" hint="1–5000 businesses">
              <input id="limit" type="number" min={1} max={5000} className={inputCls} value={criteria.limit} onChange={(e) => setCriteria({ limit: Math.max(1, Math.min(5000, Number(e.target.value) || 1)) })} />
            </Field>}

            {warning && <Alert tone="warning">{warning}</Alert>}

            <Button type="submit" className="w-full" loading={busy}>
              {busy
                ? criteria.quantity_enabled ? "Searching Foursquare first…" : "Searching all sources…"
                : "🔎 FIND BUSINESSES"}
            </Button>
          </form>
        </Card>

        <div className="min-w-0 space-y-4">
          {error && (
            <Alert tone="error" title="Business search failed" onClose={() => setError(null)}>
              {error.replace(/^Business search failed: /, "")}
            </Alert>
          )}
            {result && (
            <>
            {result.provider_summary?.partial && <Alert tone="warning" title="Some sources were unavailable">
              {Object.entries(result.provider_summary.provider_errors).map(([source, message]) => `${source}: ${message}`).join("; ")}
            </Alert>}
            <Alert tone="info">
              Sources: {Object.entries(result.provider_summary?.returned || {}).map(([source, count]) => `${source} ${count}`).join(" · ") || "none"}. {result.provider_summary?.duplicates ?? 0} duplicates merged.
            </Alert>
            <Alert tone={result.unique_count > 0 ? "success" : "info"}>
              {result.unique_count > 0
                ? `Found ${result.unique_count} unique businesses.`
                : "No source returned businesses for this search."}
              {result.unique_count > 0 && (
                <>
                  {" "}
                  Next:{" "}
                  <Link href="/qualify" className="font-semibold underline">
                    qualify these {result.unique_count} lead{result.unique_count === 1 ? "" : "s"}
                  </Link>
                  .
                </>
              )}
            </Alert>
            </>
            )}
          <Card title="Search results" description="Businesses returned by this search (saved to the database).">
            <DataTable
              testId="search-results"
              columns={leadColumns({ primary: ["business_name", "website", "email", "phone", "address", "city", "state", "zip_code", "industry"] })}
              rows={result?.leads || []}
              rowKey={(l, i) => `${l.business_name}-${l.website}-${i}`}
              loading={busy}
              onRowClick={setDetail}
              emptyMessage={result ? "No source returned businesses for this search." : "Run a search to see businesses here."}
            />
          </Card>
        </div>
      </div>

      <LeadDrawer lead={detail} onClose={() => setDetail(null)} />
    </>
  );
}
