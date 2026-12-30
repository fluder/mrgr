// GENERATED FILE -- do not edit by hand.
// Regenerate with `npm run codegen:stores` (see frontend/package.json).
// Source: agent.app.agent.agent_session.AgentSession

import { makeObservable, observable } from "mobx";
import { applyJsonPatch, JsonPatchOp } from "@/app_store/rpc/json_patch";
import { AgentTransport, callRpc } from "@/app_store/rpc/rpc";
import { registerEntity, wrapEntity } from "@/app_store/rpc/entity";
import { TabSettingsData } from "./TabSettings.generated";
import { PromptEventData, PromptEventStore } from "./PromptEvent.generated";
import { AgentOptionData } from "./AgentOption.generated";
import { WaitingMessageData } from "./WaitingMessage.generated";
import { ContextRefData } from "./ContextRef.generated";
import { PromptData, PromptStore } from "./Prompt.generated";

export interface AgentSessionData {
    // Stamped onto every @observable model's dump at runtime (see
    // common._ObservableMixin._serialize_with_tag) -- tells wrapEntity which
    // generated Store class this value belongs to. Never sent by a client.
    _entity_class_name: "AgentSession";
    id: string;
    name: string | null;
    cwd: string;
    workspace: string | null;
    member_id: string | null;
    member_kind: string | null;
    tab_settings: TabSettingsData;
    first_prompt: string | null;
    flat_history: PromptEventData[];
    loaded: boolean;
    is_streaming: boolean;
    thinking_dots: number;
    available_models: AgentOptionData[];
    available_efforts: AgentOptionData[];
    current_model: string | null;
    current_effort: string | null;
    options_loading: boolean;
    options_error: string | null;
    options_auth_required: boolean;
    context_used: number | null;
    context_window: number | null;
    waiting_messages: WaitingMessageData[];
}

export class AgentSessionStore {
    readonly _entity_class_name = "AgentSession" as const;
    id: string;
    name: string | null;
    cwd: string;
    workspace: string | null;
    member_id: string | null;
    member_kind: string | null;
    tab_settings: TabSettingsData;
    first_prompt: string | null;
    flat_history: PromptEventStore[];
    loaded: boolean;
    is_streaming: boolean;
    thinking_dots: number;
    available_models: AgentOptionData[];
    available_efforts: AgentOptionData[];
    current_model: string | null;
    current_effort: string | null;
    options_loading: boolean;
    options_error: string | null;
    options_auth_required: boolean;
    context_used: number | null;
    context_window: number | null;
    waiting_messages: WaitingMessageData[];
    private _transport: AgentTransport;
    private _chainPath: string[];

    constructor(data: AgentSessionData, transport: AgentTransport, chainPath: string[] = []) {
        this._transport = transport;
        this._chainPath = chainPath;
        this.id = wrapEntity(data.id, transport, [...chainPath, "id"]);
        this.name = wrapEntity(data.name, transport, [...chainPath, "name"]) ?? null;
        this.cwd = wrapEntity(data.cwd, transport, [...chainPath, "cwd"]);
        this.workspace = wrapEntity(data.workspace, transport, [...chainPath, "workspace"]) ?? null;
        this.member_id = wrapEntity(data.member_id, transport, [...chainPath, "member_id"]) ?? null;
        this.member_kind = wrapEntity(data.member_kind, transport, [...chainPath, "member_kind"]) ?? null;
        this.tab_settings = wrapEntity(data.tab_settings, transport, [...chainPath, "tab_settings"]);
        this.first_prompt = wrapEntity(data.first_prompt, transport, [...chainPath, "first_prompt"]) ?? null;
        this.flat_history = wrapEntity(data.flat_history, transport, [...chainPath, "flat_history"]);
        this.loaded = wrapEntity(data.loaded, transport, [...chainPath, "loaded"]);
        this.is_streaming = wrapEntity(data.is_streaming, transport, [...chainPath, "is_streaming"]);
        this.thinking_dots = wrapEntity(data.thinking_dots, transport, [...chainPath, "thinking_dots"]);
        this.available_models = wrapEntity(data.available_models, transport, [...chainPath, "available_models"]);
        this.available_efforts = wrapEntity(data.available_efforts, transport, [...chainPath, "available_efforts"]);
        this.current_model = wrapEntity(data.current_model, transport, [...chainPath, "current_model"]) ?? null;
        this.current_effort = wrapEntity(data.current_effort, transport, [...chainPath, "current_effort"]) ?? null;
        this.options_loading = wrapEntity(data.options_loading, transport, [...chainPath, "options_loading"]);
        this.options_error = wrapEntity(data.options_error, transport, [...chainPath, "options_error"]) ?? null;
        this.options_auth_required = wrapEntity(data.options_auth_required, transport, [...chainPath, "options_auth_required"]);
        this.context_used = wrapEntity(data.context_used, transport, [...chainPath, "context_used"]) ?? null;
        this.context_window = wrapEntity(data.context_window, transport, [...chainPath, "context_window"]) ?? null;
        this.waiting_messages = wrapEntity(data.waiting_messages, transport, [...chainPath, "waiting_messages"]);
        makeObservable(this, {
            id: observable,
            name: observable,
            cwd: observable,
            workspace: observable,
            member_id: observable,
            member_kind: observable,
            tab_settings: observable,
            first_prompt: observable,
            flat_history: observable,
            loaded: observable,
            is_streaming: observable,
            thinking_dots: observable,
            available_models: observable,
            available_efforts: observable,
            current_model: observable,
            current_effort: observable,
            options_loading: observable,
            options_error: observable,
            options_auth_required: observable,
            context_used: observable,
            context_window: observable,
            waiting_messages: observable,
        });
    }

    applyPatch(op: JsonPatchOp): void {
        applyJsonPatch(this, op);
    }

    async run_prompt(message: string, context_files: string[] | null, context_refs?: ContextRefData[] | null, session?: any, attachments?: string[] | null): Promise<any> {
        return callRpc(this._transport, this._chainPath, "run_prompt", [message, context_files, context_refs, session, attachments], {});
    }

    async history_failed(): Promise<any> {
        return callRpc(this._transport, this._chainPath, "history_failed", [], {});
    }

    async older_items(before: number, limit?: number): Promise<any> {
        return callRpc(this._transport, this._chainPath, "older_items", [before, limit], {});
    }

    async newer_items(after: number, limit?: number): Promise<any> {
        return callRpc(this._transport, this._chainPath, "newer_items", [after, limit], {});
    }

    async find_text(text: string, session?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "find_text", [text, session], {});
    }

    async restore_history(history: PromptData[], done_count: number, saved: number): Promise<any> {
        return callRpc(this._transport, this._chainPath, "restore_history", [history, done_count, saved], {});
    }

    async start_in_background(): Promise<any> {
        return callRpc(this._transport, this._chainPath, "start_in_background", [], {});
    }

    async stop_engine(): Promise<any> {
        return callRpc(this._transport, this._chainPath, "stop_engine", [], {});
    }

    async restart_engine(): Promise<any> {
        return callRpc(this._transport, this._chainPath, "restart_engine", [], {});
    }

    async update_settings(model?: string | null, effort?: string | null, backend?: string | null, readonly_mode?: boolean | null, draft_prompt?: string | null, position?: number | null): Promise<any> {
        return callRpc(this._transport, this._chainPath, "update_settings", [model, effort, backend, readonly_mode, draft_prompt, position], {});
    }

    async remove_waiting_message(message_id: string): Promise<any> {
        return callRpc(this._transport, this._chainPath, "remove_waiting_message", [message_id], {});
    }

    async steer(text: string): Promise<any> {
        return callRpc(this._transport, this._chainPath, "steer", [text], {});
    }

    async interrupt(): Promise<any> {
        return callRpc(this._transport, this._chainPath, "interrupt", [], {});
    }
}

registerEntity("AgentSession", AgentSessionStore);
