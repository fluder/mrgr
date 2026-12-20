// GENERATED FILE -- do not edit by hand.
// Regenerate with `npm run codegen:stores` (see frontend/package.json).
// Source: agent.app.agent.agent_session.Prompt

import { makeObservable, observable } from "mobx";
import { applyJsonPatch, JsonPatchOp } from "@/app_store/rpc/json_patch";
import { AgentTransport, callRpc } from "@/app_store/rpc/rpc";
import { registerEntity, wrapEntity } from "@/app_store/rpc/entity";
import { PromptEventData, PromptEventStore } from "./PromptEvent.generated";
import { AttachmentData } from "./Attachment.generated";
import { IncomingItemData } from "./IncomingItem.generated";

export interface PromptData {
    // Stamped onto every @observable model's dump at runtime (see
    // common._ObservableMixin._serialize_with_tag) -- tells wrapEntity which
    // generated Store class this value belongs to. Never sent by a client.
    _entity_class_name: "Prompt";
    text: string;
    in_progress: boolean;
    phase: string;
    events: PromptEventData[];
    attachments: AttachmentData[];
    sent_at: string;
    sent: string;
    composed: boolean;
    incoming: IncomingItemData[];
}

export class PromptStore {
    readonly _entity_class_name = "Prompt" as const;
    text: string;
    in_progress: boolean;
    phase: string;
    events: PromptEventStore[];
    attachments: AttachmentData[];
    sent_at: string;
    sent: string;
    composed: boolean;
    incoming: IncomingItemData[];
    private _transport: AgentTransport;
    private _chainPath: string[];

    constructor(data: PromptData, transport: AgentTransport, chainPath: string[] = []) {
        this._transport = transport;
        this._chainPath = chainPath;
        this.text = wrapEntity(data.text, transport, [...chainPath, "text"]);
        this.in_progress = wrapEntity(data.in_progress, transport, [...chainPath, "in_progress"]);
        this.phase = wrapEntity(data.phase, transport, [...chainPath, "phase"]);
        this.events = wrapEntity(data.events, transport, [...chainPath, "events"]);
        this.attachments = wrapEntity(data.attachments, transport, [...chainPath, "attachments"]);
        this.sent_at = wrapEntity(data.sent_at, transport, [...chainPath, "sent_at"]);
        this.sent = wrapEntity(data.sent, transport, [...chainPath, "sent"]);
        this.composed = wrapEntity(data.composed, transport, [...chainPath, "composed"]);
        this.incoming = wrapEntity(data.incoming, transport, [...chainPath, "incoming"]);
        makeObservable(this, {
            text: observable,
            in_progress: observable,
            phase: observable,
            events: observable,
            attachments: observable,
            sent_at: observable,
            sent: observable,
            composed: observable,
            incoming: observable,
        });
    }

    applyPatch(op: JsonPatchOp): void {
        applyJsonPatch(this, op);
    }

    async user_item(): Promise<any> {
        return callRpc(this._transport, this._chainPath, "user_item", [], {});
    }

    async push_event(event: PromptEventData): Promise<any> {
        return callRpc(this._transport, this._chainPath, "push_event", [event], {});
    }
}

registerEntity("Prompt", PromptStore);
