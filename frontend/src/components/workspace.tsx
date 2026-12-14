"use client";

import { useCallback, useEffect, useState } from "react";
import { DraftEditor, SendConfirmModal, SendResultCard, useDraftSender } from "./drafts";
import { JobPanel } from "./shell";
import { api, ApiError } from "@/lib/api";
import type { Draft, EmailOptions, Proposal, SenderAccount } from "@/lib/types";

/** Accounts, proposals and dropdown options used by the email pages. */
export function useEmailRefs() {
  const [accounts, setAccounts] = useState<SenderAccount[]>([]);
  const [defaultAccount, setDefaultAccount] = useState<number | null>(null);
  const [proposals, setProposals] = useState<Proposal[]>([]);
  const [options, setOptions] = useState<EmailOptions | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    Promise.all([api.accounts(), api.proposals(), api.emailOptions()])
      .then(([a, p, o]) => {
        setAccounts(a.accounts);
        setDefaultAccount(a.default_id);
        setProposals(p.proposals);
        setOptions(o);
        setError(null);
      })
      .catch((e) => setError(e instanceof ApiError ? e.message : String(e)));
  }, []);

  return { accounts, defaultAccount, proposals, options, error };
}

/**
 * Review, edit and send one email (the same editor and confirmation as the
 * Campaigns page). Open a draft by setting `draftId`.
 */
export function DraftWorkspace({
  draftId,
  onClose,
  onChanged,
  accounts,
  proposals,
}: {
  draftId: number | null;
  onClose: () => void;
  onChanged: () => void;
  accounts: SenderAccount[];
  proposals: Proposal[];
}) {
  const [confirm, setConfirm] = useState<Draft[] | null>(null);
  const sender = useDraftSender(onChanged);
  const changed = useCallback(() => onChanged(), [onChanged]);

  return (
    <>
      {(sender.job.job || sender.job.error) && (
        <div className="mt-6 space-y-4">
          <JobPanel job={sender.job.job} error={sender.job.error} title={sender.job.job?.params?.dry_run === false ? "Sending" : "Dry run"} />
          {sender.result && <SendResultCard result={sender.result} />}
        </div>
      )}
      {sender.error && <p className="mt-4 text-sm text-rose-700">{sender.error}</p>}
      <DraftEditor
        draftId={draftId}
        onClose={onClose}
        onChanged={changed}
        onSendNow={(d) => {
          onClose();
          setConfirm([d]);
        }}
        accounts={accounts}
        proposals={proposals}
        recipientTypes={[]}
      />
      <SendConfirmModal
        drafts={confirm}
        accounts={accounts}
        dryRun={sender.dryRun}
        onCancel={() => setConfirm(null)}
        onRemove={(id) => setConfirm((list) => (list || []).filter((d) => d.id !== id))}
        onConfirm={(ids) => {
          setConfirm(null);
          sender.start(ids);
        }}
      />
    </>
  );
}
