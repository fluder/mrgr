// GENERATED FILE -- do not edit by hand.
// Regenerate with `npm run codegen:stores` (see frontend/package.json).
// Source: agent.app.team.project_team.ProjectTeam

import { makeObservable, observable } from "mobx";
import { applyJsonPatch, JsonPatchOp } from "@/app_store/rpc/json_patch";
import { AgentTransport, callRpc } from "@/app_store/rpc/rpc";
import { registerEntity, wrapEntity } from "@/app_store/rpc/entity";
import { TeamSettingsData } from "./TeamSettings.generated";
import { ProjectMemberData, ProjectMemberStore } from "./ProjectMember.generated";
import { ProjectLinkData, ProjectLinkStore } from "./ProjectLink.generated";
import { TeamMessageData } from "./TeamMessage.generated";
import { TeamTaskData } from "./TeamTask.generated";
import { KbEntryData } from "./KbEntry.generated";
import { ReminderData } from "./Reminder.generated";
import { TeamUsageData } from "./TeamUsage.generated";
import { BudgetStatusData } from "./BudgetStatus.generated";
import { QueueItemData } from "./QueueItem.generated";

export interface ProjectTeamData {
    // Stamped onto every @observable model's dump at runtime (see
    // common._ObservableMixin._serialize_with_tag) -- tells wrapEntity which
    // generated Store class this value belongs to. Never sent by a client.
    _entity_class_name: "ProjectTeam";
    team_id: string | null;
    team_name: string;
    branch: string | null;
    settings: TeamSettingsData;
    members: ProjectMemberData[];
    contact: string | null;
    picked_contact: string | null;
    links: ProjectLinkData[];
    project_names: Record<string, string>;
    messages: TeamMessageData[];
    tasks: TeamTaskData[];
    knowledge: KbEntryData[];
    reminders: ReminderData[];
    usage: TeamUsageData;
    budget: BudgetStatusData;
    telegram_people: Record<string, string>;
    queue: QueueItemData[];
    doer_stats: Record<string, Record<string, number>>;
}

export class ProjectTeamStore {
    readonly _entity_class_name = "ProjectTeam" as const;
    team_id: string | null;
    team_name: string;
    branch: string | null;
    settings: TeamSettingsData;
    members: ProjectMemberStore[];
    contact: string | null;
    picked_contact: string | null;
    links: ProjectLinkStore[];
    project_names: Record<string, string>;
    messages: TeamMessageData[];
    tasks: TeamTaskData[];
    knowledge: KbEntryData[];
    reminders: ReminderData[];
    usage: TeamUsageData;
    budget: BudgetStatusData;
    telegram_people: Record<string, string>;
    queue: QueueItemData[];
    doer_stats: Record<string, Record<string, number>>;
    private _transport: AgentTransport;
    private _chainPath: string[];

    constructor(data: ProjectTeamData, transport: AgentTransport, chainPath: string[] = []) {
        this._transport = transport;
        this._chainPath = chainPath;
        this.team_id = wrapEntity(data.team_id, transport, [...chainPath, "team_id"]) ?? null;
        this.team_name = wrapEntity(data.team_name, transport, [...chainPath, "team_name"]);
        this.branch = wrapEntity(data.branch, transport, [...chainPath, "branch"]) ?? null;
        this.settings = wrapEntity(data.settings, transport, [...chainPath, "settings"]);
        this.members = wrapEntity(data.members, transport, [...chainPath, "members"]);
        this.contact = wrapEntity(data.contact, transport, [...chainPath, "contact"]) ?? null;
        this.picked_contact = wrapEntity(data.picked_contact, transport, [...chainPath, "picked_contact"]) ?? null;
        this.links = wrapEntity(data.links, transport, [...chainPath, "links"]);
        this.project_names = wrapEntity(data.project_names, transport, [...chainPath, "project_names"]);
        this.messages = wrapEntity(data.messages, transport, [...chainPath, "messages"]);
        this.tasks = wrapEntity(data.tasks, transport, [...chainPath, "tasks"]);
        this.knowledge = wrapEntity(data.knowledge, transport, [...chainPath, "knowledge"]);
        this.reminders = wrapEntity(data.reminders, transport, [...chainPath, "reminders"]);
        this.usage = wrapEntity(data.usage, transport, [...chainPath, "usage"]);
        this.budget = wrapEntity(data.budget, transport, [...chainPath, "budget"]);
        this.telegram_people = wrapEntity(data.telegram_people, transport, [...chainPath, "telegram_people"]);
        this.queue = wrapEntity(data.queue, transport, [...chainPath, "queue"]);
        this.doer_stats = wrapEntity(data.doer_stats, transport, [...chainPath, "doer_stats"]);
        makeObservable(this, {
            team_id: observable,
            team_name: observable,
            branch: observable,
            settings: observable,
            members: observable,
            contact: observable,
            picked_contact: observable,
            links: observable,
            project_names: observable,
            messages: observable,
            tasks: observable,
            knowledge: observable,
            reminders: observable,
            usage: observable,
            budget: observable,
            telegram_people: observable,
            queue: observable,
            doer_stats: observable,
        });
    }

    applyPatch(op: JsonPatchOp): void {
        applyJsonPatch(this, op);
    }

    async older_items(member_id: any, before: any, limit?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "older_items", [member_id, before, limit], {});
    }

    async newer_items(member_id: any, after: any, limit?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "newer_items", [member_id, after, limit], {});
    }

    async find_text(member_id: any, text: any, session?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "find_text", [member_id, text, session], {});
    }

    async messages_since(seq: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "messages_since", [seq], {});
    }

    async member_state(pm: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "member_state", [pm], {});
    }

    async member_of_session(session_id: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "member_of_session", [session_id], {});
    }

    async configure(team_id: any, on_members: any, branch?: any, reminder_tokens?: any, rotate_tokens?: any, tail_items?: any, rounds_limit?: any, session?: any, budget?: any, idle_restart_minutes?: any, time_zone?: any, idle_prompt_minutes?: any, rotate_percent?: any, idle_alert_seconds?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "configure", [team_id, on_members, branch, reminder_tokens, rotate_tokens, tail_items, rounds_limit, session, budget, idle_restart_minutes, time_zone, idle_prompt_minutes, rotate_percent, idle_alert_seconds], {});
    }

    async linkable_projects(repo_urls: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "linkable_projects", [repo_urls], {});
    }

    async set_link(repo_url: any, on: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "set_link", [repo_url, on], {});
    }

    async set_link_limit(repo_url: any, limit: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "set_link_limit", [repo_url, limit], {});
    }

    async set_contact(member_id: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "set_contact", [member_id], {});
    }

    async send_message(member_id: any, text: any, attachments?: any, context_files?: any, context_refs?: any, answer_to?: any, click?: any, seen_text?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "send_message", [member_id, text, attachments, context_files, context_refs, answer_to, click, seen_text], {});
    }

    async send_from_member(member_id: any, to: any, text: any, urgent?: any, files?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "send_from_member", [member_id, to, text, urgent, files], {});
    }

    async confirm_draft(member_id: any, draft_id: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "confirm_draft", [member_id, draft_id], {});
    }

    async mark_read(member_id: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "mark_read", [member_id], {});
    }

    async rotate(member_id: any, reason?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "rotate", [member_id, reason], {});
    }

    async running_members(member_ids?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "running_members", [member_ids], {});
    }

    async preview(member_id: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "preview", [member_id], {});
    }

    async ack(member_id: any, msg_id: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "ack", [member_id, msg_id], {});
    }

    async react(msg_id: any, emoji: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "react", [msg_id, emoji], {});
    }

    async pin_message(member_id: any, n: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "pin_message", [member_id, n], {});
    }

    async unpin_message(member_id: any, n: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "unpin_message", [member_id, n], {});
    }

    async write_note(member_id: any, text: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "write_note", [member_id, text], {});
    }

    async write_note_section(member_id: any, section: any, text: any, append?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "write_note_section", [member_id, section, text, append], {});
    }

    async read_note(member_id: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "read_note", [member_id], {});
    }

    async task_new(actor: any, task_id: any, title?: any, ref?: any, parent?: any, description?: any, note?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "task_new", [actor, task_id, title, ref, parent, description, note], {});
    }

    async task_start(member_id: any, task_id: any, title?: any, ref?: any, parent?: any, description?: any, note?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "task_start", [member_id, task_id, title, ref, parent, description, note], {});
    }

    async task_switch(member_id: any, task_id: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "task_switch", [member_id, task_id], {});
    }

    async task_assign(actor: any, task_id: any, assignee: any, note?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "task_assign", [actor, task_id, assignee, note], {});
    }

    async task_collapse(task_id: any, collapsed: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "task_collapse", [task_id, collapsed], {});
    }

    async task_done(member_id: any, task_id: any, note?: any, hand_back?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "task_done", [member_id, task_id, note, hand_back], {});
    }

    async task_own(actor: any, task_id: any, owner: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "task_own", [actor, task_id, owner], {});
    }

    async task_parent(actor: any, task_id: any, parent: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "task_parent", [actor, task_id, parent], {});
    }

    async task_watch(actor: any, task_id: any, watch?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "task_watch", [actor, task_id, watch], {});
    }

    async task_comment(actor: any, task_id: any, text: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "task_comment", [actor, task_id, text], {});
    }

    async task_edit_comment(actor: any, task_id: any, text?: any, remove?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "task_edit_comment", [actor, task_id, text, remove], {});
    }

    async task_note_read(member_id: any, task_id: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "task_note_read", [member_id, task_id], {});
    }

    async task_note_write(actor: any, task_id: any, text: any, doer_session?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "task_note_write", [actor, task_id, text, doer_session], {});
    }

    async task_rename(actor: any, task_id: any, title: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "task_rename", [actor, task_id, title], {});
    }

    async task_tag(actor: any, task_id: any, tags: any, remove?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "task_tag", [actor, task_id, tags, remove], {});
    }

    async task_close(actor: any, task_id: any, note?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "task_close", [actor, task_id, note], {});
    }

    async task_reopen(actor: any, task_id: any, note?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "task_reopen", [actor, task_id, note], {});
    }

    async task_transfer(member_id: any, task_id: any, to: any, note?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "task_transfer", [member_id, task_id, to, note], {});
    }

    async task_deliver(member_id: any, task_id: any, note?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "task_deliver", [member_id, task_id, note], {});
    }

    async task_changes(task: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "task_changes", [task], {});
    }

    async task_withdraw(member_id: any, task_id: any, note?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "task_withdraw", [member_id, task_id, note], {});
    }

    async task_drop(member_id: any, task_id: any, changes?: any, note?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "task_drop", [member_id, task_id, changes, note], {});
    }

    async task_describe(member_id: any, task_id: any, change: any, text: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "task_describe", [member_id, task_id, change, text], {});
    }

    async task_squash(member_id: any, task_id: any, change: any, into?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "task_squash", [member_id, task_id, change, into], {});
    }

    async task_split(member_id: any, task_id: any, change: any, paths: any, text: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "task_split", [member_id, task_id, change, paths, text], {});
    }

    async task_move(member_id: any, task_id: any, into: any, changes?: any, note?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "task_move", [member_id, task_id, into, changes, note], {});
    }

    async task_lost(actor: any, task_id: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "task_lost", [actor, task_id], {});
    }

    async task_restore(actor: any, task_id: any, commits?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "task_restore", [actor, task_id, commits], {});
    }

    async task_history(task_id: any, before?: any, limit?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "task_history", [task_id, before, limit], {});
    }

    async task_texts(task_id: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "task_texts", [task_id], {});
    }

    async task_info(task: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "task_info", [task], {});
    }

    async task_pause(actor: any, task_id: any, note: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "task_pause", [actor, task_id, note], {});
    }

    async task_resume(actor: any, task_id: any, note?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "task_resume", [actor, task_id, note], {});
    }

    async ui_set_task_description(task_id: any, text: any, attachments?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "ui_set_task_description", [task_id, text, attachments], {});
    }

    async ui_create_task(task_id: any, title: any, assignee?: any, description?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "ui_create_task", [task_id, title, assignee, description], {});
    }

    async ui_assign_task(task_id: any, member_id: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "ui_assign_task", [task_id, member_id], {});
    }

    async ui_comment_task(task_id: any, text: any, attachments?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "ui_comment_task", [task_id, text, attachments], {});
    }

    async ui_mark_task_seen(task_id: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "ui_mark_task_seen", [task_id], {});
    }

    async ui_close_task(task_id: any, note?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "ui_close_task", [task_id, note], {});
    }

    async ui_pause_task(task_id: any, note: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "ui_pause_task", [task_id, note], {});
    }

    async ui_resume_task(task_id: any, note?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "ui_resume_task", [task_id, note], {});
    }

    async ui_reopen_task(task_id: any, note?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "ui_reopen_task", [task_id, note], {});
    }

    async ui_lost_changes(task_id: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "ui_lost_changes", [task_id], {});
    }

    async ui_restore_changes(task_id: any, commits: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "ui_restore_changes", [task_id, commits], {});
    }

    async ui_drop_task(task_id: any, note?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "ui_drop_task", [task_id, note], {});
    }

    async ui_reset_generic(member_id: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "ui_reset_generic", [member_id], {});
    }

    async ui_watch_task(task_id: any, watch?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "ui_watch_task", [task_id, watch], {});
    }

    async doer_of_session(session_id: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "doer_of_session", [session_id], {});
    }

    async doer_cold(member_id: any, task_id: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "doer_cold", [member_id, task_id], {});
    }

    async queue_add(member_id: any, task_id: any, instruction: any, by?: any, priority?: any, brk?: any, hold?: any, kb?: any, files?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "queue_add", [member_id, task_id, instruction, by, priority, brk, hold, kb, files], {});
    }

    async queue_priority(member_id: any, item_id: any, priority: any, brk?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "queue_priority", [member_id, item_id, priority, brk], {});
    }

    async queue_of(member_id: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "queue_of", [member_id], {});
    }

    async queue_kb(member_id: any, item_id: any, ids: any, now?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "queue_kb", [member_id, item_id, ids, now], {});
    }

    async queue_hold(member_id: any, item_id: any, reason: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "queue_hold", [member_id, item_id, reason], {});
    }

    async queue_release(member_id: any, item_id: any, text: any, priority?: any, brk?: any, files?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "queue_release", [member_id, item_id, text, priority, brk, files], {});
    }

    async queue_remove(member_id: any, item_id: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "queue_remove", [member_id, item_id], {});
    }

    async submit(session_id: any, text: any, blocked?: any, files?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "submit", [session_id, text, blocked, files], {});
    }

    async generic_reset(member_id: any, by?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "generic_reset", [member_id, by], {});
    }

    async kb_add(member_id: any, text: any, kind?: any, why?: any, from_user?: any, by_user?: any, tags?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "kb_add", [member_id, text, kind, why, from_user, by_user, tags], {});
    }

    async kb_update(member_id: any, entry_id: any, text?: any, kind?: any, why?: any, by_user?: any, tags?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "kb_update", [member_id, entry_id, text, kind, why, by_user, tags], {});
    }

    async kb_remove(member_id: any, entry_id: any, by_user?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "kb_remove", [member_id, entry_id, by_user], {});
    }

    async kb_pin(member_id: any, entry_id: any, on?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "kb_pin", [member_id, entry_id, on], {});
    }

    async kb_search(member_id: any, query: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "kb_search", [member_id, query], {});
    }

    async ui_kb_add(member_id: any, text: any, kind?: any, why?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "ui_kb_add", [member_id, text, kind, why], {});
    }

    async ui_kb_update(member_id: any, entry_id: any, text: any, kind: any, why?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "ui_kb_update", [member_id, entry_id, text, kind, why], {});
    }

    async ui_kb_remove(member_id: any, entry_id: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "ui_kb_remove", [member_id, entry_id], {});
    }

    async ui_kb_export(member_id: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "ui_kb_export", [member_id], {});
    }

    async ui_kb_import_check(member_id: any, text: any, mode?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "ui_kb_import_check", [member_id, text, mode], {});
    }

    async ui_kb_import(member_id: any, text: any, mode?: any, state?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "ui_kb_import", [member_id, text, mode, state], {});
    }

    async reminder_text(member_id: any, event: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "reminder_text", [member_id, event], {});
    }

    async reminder_list(member_id: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "reminder_list", [member_id], {});
    }

    async reminder_show(member_id: any, event: any, session_id?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "reminder_show", [member_id, event, session_id], {});
    }

    async reminder_set(member_id: any, event: any, text: any, session_id?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "reminder_set", [member_id, event, text, session_id], {});
    }

    async reminder_for_command(member_id: any, command: any, session_id?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "reminder_for_command", [member_id, command, session_id], {});
    }

    async ui_reminder_events(): Promise<any> {
        return callRpc(this._transport, this._chainPath, "ui_reminder_events", [], {});
    }

    async ui_reminder_set(member_id: any, event: any, text: any, version: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "ui_reminder_set", [member_id, event, text, version], {});
    }

    async ui_reminder_delete(member_id: any, event: any, version: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "ui_reminder_delete", [member_id, event, version], {});
    }

    async ui_reminder_history(member_id: any, event: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "ui_reminder_history", [member_id, event], {});
    }

    async ui_reminder_restore(member_id: any, event: any, version: any, current: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "ui_reminder_restore", [member_id, event, version, current], {});
    }

    async timer_add(member_id: any, kind: any, spec: any, text: any, by?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "timer_add", [member_id, kind, spec, text, by], {});
    }

    async timer_switch(member_id: any, timer_id: any, on: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "timer_switch", [member_id, timer_id, on], {});
    }

    async timer_remove(member_id: any, timer_id: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "timer_remove", [member_id, timer_id], {});
    }

    async timer_info(t: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "timer_info", [t], {});
    }

    async timer_list(member_id: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "timer_list", [member_id], {});
    }

    async set_telegram(member_id: any, token?: any, ids?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "set_telegram", [member_id, token, ids], {});
    }
}

registerEntity("ProjectTeam", ProjectTeamStore);
