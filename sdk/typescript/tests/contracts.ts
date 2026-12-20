import type { actions } from "../index.js"

type Api = ReturnType<typeof actions>
type Assert<T extends true> = T
type WindowArgs = Parameters<Api["calendar"]["list"]>[0]
type WindowResult = Awaited<ReturnType<Api["calendar"]["list"]>>
type MailboxArgs = Parameters<Api["mail"]["list_bindings"]>

type ReplyArgs = Parameters<Api["sync"]["send_message"]>[0]
type EditArgs = Parameters<Api["wiki"]["update_markdown"]>[0]
type PageVersion = Awaited<ReturnType<Api["wiki"]["get_markdown"]>>["updated_at"]
type TrialArgs = Parameters<Api["flows"]["run_assistant"]>[0]
type TrialProposal = Awaited<ReturnType<Api["flows"]["run_assistant"]>>
type ActionLookup = Parameters<Api["action"]["status"]>[0]
type PageProposal = Awaited<ReturnType<Api["wiki"]["create_page"]>>

export type ContractChecks = [
  Assert<{ start_at: string, end_at: string } extends WindowArgs ? true : false>,
  Assert<{ start_at: string } extends WindowArgs ? false : true>,
  Assert<"company_id" extends keyof WindowArgs ? false : true>,
  Assert<string extends WindowArgs["limit"] ? false : true>,
  Assert<true extends WindowResult["complete_calendar"] ? false : true>,
  Assert<[] extends MailboxArgs ? true : false>,
  Assert<[{ email: string }] extends MailboxArgs ? false : true>,
  Assert<"mentioned_user_ids" extends keyof ReplyArgs ? false : true>,
  Assert<{ channel_id: string, text: string } extends ReplyArgs ? false : true>,
  Assert<"pending_approval" extends PageProposal["status"] ? true : false>,
  Assert<{ wiki_page_id: string, markdown: string, expected_updated_at: PageVersion } extends EditArgs ? true : false>,
  Assert<{ wiki_page_id: string, markdown: string } extends EditArgs ? false : true>,
  Assert<Extract<"title" | "create_revision", keyof EditArgs> extends never ? true : false>,
  Assert<{ flow_id: string, version: string, message: string } extends TrialArgs ? true : false>,
  Assert<{ flow_id: string, message: string } extends TrialArgs ? false : true>,
  Assert<Extract<"request_id" | "tools" | "context_id" | "task_id" | "user_id", keyof TrialArgs> extends never ? true : false>,
  Assert<TrialProposal extends PageProposal ? true : false>,
  Assert<keyof ActionLookup extends "pending_action_id" ? true : false>,
  Assert<"approve" extends keyof Api["action"] ? false : true>,
  Assert<"delete_page" extends keyof Api["wiki"] ? false : true>
]
