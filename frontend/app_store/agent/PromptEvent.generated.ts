// GENERATED FILE -- do not edit by hand.
// Regenerate with `npm run codegen:stores` (see frontend/package.json).
// Source: agent.shared.types.prompt_event.PromptEvent

import { makeObservable, observable } from "mobx";
import { applyJsonPatch, JsonPatchOp } from "@/app_store/rpc/json_patch";
import { AgentTransport, callRpc } from "@/app_store/rpc/rpc";
import { registerEntity, wrapEntity } from "@/app_store/rpc/entity";
import { PromptEventType } from "./PromptEventType.generated";
import { AttachmentData } from "./Attachment.generated";
import { IncomingItemData } from "./IncomingItem.generated";
import { ContextRefData } from "./ContextRef.generated";

export interface PromptEventData {
    // Stamped onto every @observable model's dump at runtime (see
    // common._ObservableMixin._serialize_with_tag) -- tells wrapEntity which
    // generated Store class this value belongs to. Never sent by a client.
    _entity_class_name: "PromptEvent";
    type: PromptEventType;
    content: string;
    tool_name: string;
    tool_input: Record<string, unknown>;
    tool_status: string;
    tool_output: string;
    tool_output_chars: number;
    tool_duration_ms: number;
    source: string;
    path: string;
    event_id: string;
    command: string;
    explanation: string;
    auth_required: boolean;
    stop_reason: string;
    usage: Record<string, unknown> | null;
    attachments: AttachmentData[];
    sent: string;
    composed: boolean;
    incoming: IncomingItemData[];
    context_files: string[];
    context_refs: ContextRefData[];
    n: number | null;
    event_datetime: string;
}

export class PromptEventStore {
    readonly _entity_class_name = "PromptEvent" as const;
    type: PromptEventType;
    content: string;
    tool_name: string;
    tool_input: Record<string, unknown>;
    tool_status: string;
    tool_output: string;
    tool_output_chars: number;
    tool_duration_ms: number;
    source: string;
    path: string;
    event_id: string;
    command: string;
    explanation: string;
    auth_required: boolean;
    stop_reason: string;
    usage: Record<string, unknown> | null;
    attachments: AttachmentData[];
    sent: string;
    composed: boolean;
    incoming: IncomingItemData[];
    context_files: string[];
    context_refs: ContextRefData[];
    n: number | null;
    event_datetime: string;
    private _transport: AgentTransport;
    private _chainPath: string[];

    constructor(data: PromptEventData, transport: AgentTransport, chainPath: string[] = []) {
        this._transport = transport;
        this._chainPath = chainPath;
        this.type = wrapEntity(data.type, transport, [...chainPath, "type"]);
        this.content = wrapEntity(data.content, transport, [...chainPath, "content"]);
        this.tool_name = wrapEntity(data.tool_name, transport, [...chainPath, "tool_name"]);
        this.tool_input = wrapEntity(data.tool_input, transport, [...chainPath, "tool_input"]);
        this.tool_status = wrapEntity(data.tool_status, transport, [...chainPath, "tool_status"]);
        this.tool_output = wrapEntity(data.tool_output, transport, [...chainPath, "tool_output"]);
        this.tool_output_chars = wrapEntity(data.tool_output_chars, transport, [...chainPath, "tool_output_chars"]);
        this.tool_duration_ms = wrapEntity(data.tool_duration_ms, transport, [...chainPath, "tool_duration_ms"]);
        this.source = wrapEntity(data.source, transport, [...chainPath, "source"]);
        this.path = wrapEntity(data.path, transport, [...chainPath, "path"]);
        this.event_id = wrapEntity(data.event_id, transport, [...chainPath, "event_id"]);
        this.command = wrapEntity(data.command, transport, [...chainPath, "command"]);
        this.explanation = wrapEntity(data.explanation, transport, [...chainPath, "explanation"]);
        this.auth_required = wrapEntity(data.auth_required, transport, [...chainPath, "auth_required"]);
        this.stop_reason = wrapEntity(data.stop_reason, transport, [...chainPath, "stop_reason"]);
        this.usage = wrapEntity(data.usage, transport, [...chainPath, "usage"]) ?? null;
        this.attachments = wrapEntity(data.attachments, transport, [...chainPath, "attachments"]);
        this.sent = wrapEntity(data.sent, transport, [...chainPath, "sent"]);
        this.composed = wrapEntity(data.composed, transport, [...chainPath, "composed"]);
        this.incoming = wrapEntity(data.incoming, transport, [...chainPath, "incoming"]);
        this.context_files = wrapEntity(data.context_files, transport, [...chainPath, "context_files"]);
        this.context_refs = wrapEntity(data.context_refs, transport, [...chainPath, "context_refs"]);
        this.n = wrapEntity(data.n, transport, [...chainPath, "n"]) ?? null;
        this.event_datetime = wrapEntity(data.event_datetime, transport, [...chainPath, "event_datetime"]);
        makeObservable(this, {
            type: observable,
            content: observable,
            tool_name: observable,
            tool_input: observable,
            tool_status: observable,
            tool_output: observable,
            tool_output_chars: observable,
            tool_duration_ms: observable,
            source: observable,
            path: observable,
            event_id: observable,
            command: observable,
            explanation: observable,
            auth_required: observable,
            stop_reason: observable,
            usage: observable,
            attachments: observable,
            sent: observable,
            composed: observable,
            incoming: observable,
            context_files: observable,
            context_refs: observable,
            n: observable,
            event_datetime: observable,
        });
    }

    applyPatch(op: JsonPatchOp): void {
        applyJsonPatch(this, op);
    }
}

registerEntity("PromptEvent", PromptEventStore);
