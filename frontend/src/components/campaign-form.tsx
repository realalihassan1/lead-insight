"use client";

// Campaign settings shared by the standalone Campaigns page and the
// Find & Qualify wizard. Keeping one component means the fields, ids and
// validation hints cannot drift between the two entry points.

import { accountLabel, TONES } from "@/components/drafts";
import { Field, inputCls } from "@/components/ui";
import type { Proposal, RecipientType, SenderAccount } from "@/lib/types";

export interface CampaignSettingsValue {
  campaignName: string;
  proposal: string;
  tone: string;
  account: number | "";
  recipientType: string;
}

export function CampaignSettingsFields({
  value,
  onChange,
  proposals,
  accounts,
  recipientTypes,
  disabled = false,
  idPrefix = "gen",
}: {
  value: CampaignSettingsValue;
  onChange: (patch: Partial<CampaignSettingsValue>) => void;
  proposals: Proposal[];
  accounts: SenderAccount[];
  recipientTypes: RecipientType[];
  disabled?: boolean;
  idPrefix?: string;
}) {
  const id = (name: string) => `${idPrefix}-${name}`;

  return (
    <div className="space-y-4">
      <Field label="Campaign name (optional)" htmlFor={id("name")} hint="Leave blank to use the search keyword and location.">
        <input
          id={id("name")}
          className={inputCls}
          value={value.campaignName}
          maxLength={120}
          placeholder="Auto: keyword / state / county"
          disabled={disabled}
          onChange={(e) => onChange({ campaignName: e.target.value })}
        />
      </Field>

      <Field
        label="Proposal for the whole campaign"
        htmlFor={id("proposal")}
        hint="Chosen once for every email in this campaign."
      >
        <select
          id={id("proposal")}
          className={inputCls}
          value={value.proposal}
          disabled={disabled}
          onChange={(e) => onChange({ proposal: e.target.value })}
        >
          <option value="auto">Best match for each lead (picked during qualification)</option>
          {proposals.map((p) => (
            <option key={p.id} value={p.id}>
              {p.id}. {p.category}
            </option>
          ))}
        </select>
      </Field>

      <Field label="Tone" htmlFor={id("tone")}>
        <select
          id={id("tone")}
          className={inputCls}
          value={value.tone}
          disabled={disabled}
          onChange={(e) => onChange({ tone: e.target.value })}
        >
          {TONES.map((t) => (
            <option key={t.key} value={t.key}>
              {t.label}
            </option>
          ))}
        </select>
      </Field>

      <Field label="Send from" htmlFor={id("account")}>
        <select
          id={id("account")}
          className={inputCls}
          value={value.account}
          disabled={disabled}
          onChange={(e) => onChange({ account: e.target.value ? Number(e.target.value) : "" })}
        >
          <option value="">Default account</option>
          {accounts.map((a) => (
            <option key={a.id} value={a.id} disabled={!a.is_active}>
              {accountLabel(a)}
              {a.is_default ? " — default" : ""}
              {!a.is_active ? " (off)" : ""}
            </option>
          ))}
        </select>
      </Field>

      <details className="text-sm">
        <summary className="cursor-pointer text-xs font-medium text-slate-600">More options</summary>
        <div className="mt-2">
          <Field
            label="Recipient type"
            htmlFor={id("type")}
            hint="Auto uses evidence from the address/job title, otherwise your default from Settings."
          >
            <select
              id={id("type")}
              className={inputCls}
              value={value.recipientType}
              disabled={disabled}
              onChange={(e) => onChange({ recipientType: e.target.value })}
            >
              <option value="auto">Auto (per lead)</option>
              {recipientTypes.map((t) => (
                <option key={t.key} value={t.key}>
                  {t.label}
                </option>
              ))}
            </select>
          </Field>
        </div>
      </details>
    </div>
  );
}
