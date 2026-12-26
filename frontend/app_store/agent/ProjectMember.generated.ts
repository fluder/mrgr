// GENERATED FILE -- do not edit by hand.
// Regenerate with `npm run codegen:stores` (see frontend/package.json).
// Source: agent.app.team.project_team.ProjectMember

import { makeObservable, observable } from "mobx";
import { applyJsonPatch, JsonPatchOp } from "@/app_store/rpc/json_patch";
import { AgentTransport, callRpc } from "@/app_store/rpc/rpc";
import { registerEntity, wrapEntity } from "@/app_store/rpc/entity";
import { PinData } from "./Pin.generated";

export interface ProjectMemberData {
    // Stamped onto every @observable model's dump at runtime (see
    // common._ObservableMixin._serialize_with_tag) -- tells wrapEntity which
    // generated Store class this value belongs to. Never sent by a client.
    _entity_class_name: "ProjectMember";
    member_id: string;
    name: string;
    role: string;
    on: boolean;
    session_id: string | null;
    state: string;
    error: string | null;
    inbox: number;
    next_reminder_at: string;
    next_reminder_text: string;
    unread: number;
    chat: string[];
    pins: PinData[];
    questions: string[];
    last_rotation: string | null;
    active_task: string | null;
    doer_task: string | null;
    memory_isolation: string;
    doer_sessions_listed: number;
    memory_hidden: string[];
    telegram_token: string;
    telegram_ids: number[];
}

export class ProjectMemberStore {
    readonly _entity_class_name = "ProjectMember" as const;
    member_id: string;
    name: string;
    role: string;
    on: boolean;
    session_id: string | null;
    state: string;
    error: string | null;
    inbox: number;
    next_reminder_at: string;
    next_reminder_text: string;
    unread: number;
    chat: string[];
    pins: PinData[];
    questions: string[];
    last_rotation: string | null;
    active_task: string | null;
    doer_task: string | null;
    memory_isolation: string;
    doer_sessions_listed: number;
    memory_hidden: string[];
    telegram_token: string;
    telegram_ids: number[];
    private _transport: AgentTransport;
    private _chainPath: string[];

    constructor(data: ProjectMemberData, transport: AgentTransport, chainPath: string[] = []) {
        this._transport = transport;
        this._chainPath = chainPath;
        this.member_id = wrapEntity(data.member_id, transport, [...chainPath, "member_id"]);
        this.name = wrapEntity(data.name, transport, [...chainPath, "name"]);
        this.role = wrapEntity(data.role, transport, [...chainPath, "role"]);
        this.on = wrapEntity(data.on, transport, [...chainPath, "on"]);
        this.session_id = wrapEntity(data.session_id, transport, [...chainPath, "session_id"]) ?? null;
        this.state = wrapEntity(data.state, transport, [...chainPath, "state"]);
        this.error = wrapEntity(data.error, transport, [...chainPath, "error"]) ?? null;
        this.inbox = wrapEntity(data.inbox, transport, [...chainPath, "inbox"]);
        this.next_reminder_at = wrapEntity(data.next_reminder_at, transport, [...chainPath, "next_reminder_at"]);
        this.next_reminder_text = wrapEntity(data.next_reminder_text, transport, [...chainPath, "next_reminder_text"]);
        this.unread = wrapEntity(data.unread, transport, [...chainPath, "unread"]);
        this.chat = wrapEntity(data.chat, transport, [...chainPath, "chat"]);
        this.pins = wrapEntity(data.pins, transport, [...chainPath, "pins"]);
        this.questions = wrapEntity(data.questions, transport, [...chainPath, "questions"]);
        this.last_rotation = wrapEntity(data.last_rotation, transport, [...chainPath, "last_rotation"]) ?? null;
        this.active_task = wrapEntity(data.active_task, transport, [...chainPath, "active_task"]) ?? null;
        this.doer_task = wrapEntity(data.doer_task, transport, [...chainPath, "doer_task"]) ?? null;
        this.memory_isolation = wrapEntity(data.memory_isolation, transport, [...chainPath, "memory_isolation"]);
        this.doer_sessions_listed = wrapEntity(data.doer_sessions_listed, transport, [...chainPath, "doer_sessions_listed"]);
        this.memory_hidden = wrapEntity(data.memory_hidden, transport, [...chainPath, "memory_hidden"]);
        this.telegram_token = wrapEntity(data.telegram_token, transport, [...chainPath, "telegram_token"]);
        this.telegram_ids = wrapEntity(data.telegram_ids, transport, [...chainPath, "telegram_ids"]);
        makeObservable(this, {
            member_id: observable,
            name: observable,
            role: observable,
            on: observable,
            session_id: observable,
            state: observable,
            error: observable,
            inbox: observable,
            next_reminder_at: observable,
            next_reminder_text: observable,
            unread: observable,
            chat: observable,
            pins: observable,
            questions: observable,
            last_rotation: observable,
            active_task: observable,
            doer_task: observable,
            memory_isolation: observable,
            doer_sessions_listed: observable,
            memory_hidden: observable,
            telegram_token: observable,
            telegram_ids: observable,
        });
    }

    applyPatch(op: JsonPatchOp): void {
        applyJsonPatch(this, op);
    }
}

registerEntity("ProjectMember", ProjectMemberStore);
