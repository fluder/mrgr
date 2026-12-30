// GENERATED FILE -- do not edit by hand.
// Regenerate with `npm run codegen:stores` (see frontend/package.json).
// Source: agent.app.deployment.terminal_session.TerminalSession

import { makeObservable, observable } from "mobx";
import { applyJsonPatch, JsonPatchOp } from "@/app_store/rpc/json_patch";
import { AgentTransport, callRpc } from "@/app_store/rpc/rpc";
import { registerEntity, wrapEntity } from "@/app_store/rpc/entity";

export interface TerminalSessionData {
    // Stamped onto every @observable model's dump at runtime (see
    // common._ObservableMixin._serialize_with_tag) -- tells wrapEntity which
    // generated Store class this value belongs to. Never sent by a client.
    _entity_class_name: "TerminalSession";
    id: string;
    shell: string;
    rows: number;
    cols: number;
    is_alive: boolean;
    claude_session_id: string | null;
    name: string | null;
    owner: string | null;
    owner_session_id: string | null;
    card_shown_at: number | null;
    ended_at: number | null;
    card_visible: boolean;
    output_chunks: string[];
    output_seq: number;
    output_end: number;
}

export class TerminalSessionStore {
    readonly _entity_class_name = "TerminalSession" as const;
    id: string;
    shell: string;
    rows: number;
    cols: number;
    is_alive: boolean;
    claude_session_id: string | null;
    name: string | null;
    owner: string | null;
    owner_session_id: string | null;
    card_shown_at: number | null;
    ended_at: number | null;
    card_visible: boolean;
    output_chunks: string[];
    output_seq: number;
    output_end: number;
    private _transport: AgentTransport;
    private _chainPath: string[];

    constructor(data: TerminalSessionData, transport: AgentTransport, chainPath: string[] = []) {
        this._transport = transport;
        this._chainPath = chainPath;
        this.id = wrapEntity(data.id, transport, [...chainPath, "id"]);
        this.shell = wrapEntity(data.shell, transport, [...chainPath, "shell"]);
        this.rows = wrapEntity(data.rows, transport, [...chainPath, "rows"]);
        this.cols = wrapEntity(data.cols, transport, [...chainPath, "cols"]);
        this.is_alive = wrapEntity(data.is_alive, transport, [...chainPath, "is_alive"]);
        this.claude_session_id = wrapEntity(data.claude_session_id, transport, [...chainPath, "claude_session_id"]) ?? null;
        this.name = wrapEntity(data.name, transport, [...chainPath, "name"]) ?? null;
        this.owner = wrapEntity(data.owner, transport, [...chainPath, "owner"]) ?? null;
        this.owner_session_id = wrapEntity(data.owner_session_id, transport, [...chainPath, "owner_session_id"]) ?? null;
        this.card_shown_at = wrapEntity(data.card_shown_at, transport, [...chainPath, "card_shown_at"]) ?? null;
        this.ended_at = wrapEntity(data.ended_at, transport, [...chainPath, "ended_at"]) ?? null;
        this.card_visible = wrapEntity(data.card_visible, transport, [...chainPath, "card_visible"]);
        this.output_chunks = wrapEntity(data.output_chunks, transport, [...chainPath, "output_chunks"]);
        this.output_seq = wrapEntity(data.output_seq, transport, [...chainPath, "output_seq"]);
        this.output_end = wrapEntity(data.output_end, transport, [...chainPath, "output_end"]);
        makeObservable(this, {
            id: observable,
            shell: observable,
            rows: observable,
            cols: observable,
            is_alive: observable,
            claude_session_id: observable,
            name: observable,
            owner: observable,
            owner_session_id: observable,
            card_shown_at: observable,
            ended_at: observable,
            card_visible: observable,
            output_chunks: observable,
            output_seq: observable,
            output_end: observable,
        });
    }

    applyPatch(op: JsonPatchOp): void {
        applyJsonPatch(this, op);
    }

    async send_keys(keys: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "send_keys", [keys], {});
    }

    async get_scrollback_text(): Promise<any> {
        return callRpc(this._transport, this._chainPath, "get_scrollback_text", [], {});
    }

    async get_output_before(before: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "get_output_before", [before], {});
    }

    async resize(cols: any, rows: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "resize", [cols, rows], {});
    }
}

registerEntity("TerminalSession", TerminalSessionStore);
