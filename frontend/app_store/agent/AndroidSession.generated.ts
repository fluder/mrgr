// GENERATED FILE -- do not edit by hand.
// Regenerate with `npm run codegen:stores` (see frontend/package.json).
// Source: agent.app.android.android_session.AndroidSession

import { makeObservable, observable } from "mobx";
import { applyJsonPatch, JsonPatchOp } from "@/app_store/rpc/json_patch";
import { AgentTransport, callRpc } from "@/app_store/rpc/rpc";
import { registerEntity, wrapEntity } from "@/app_store/rpc/entity";

export interface AndroidSessionData {
    // Stamped onto every @observable model's dump at runtime (see
    // common._ObservableMixin._serialize_with_tag) -- tells wrapEntity which
    // generated Store class this value belongs to. Never sent by a client.
    _entity_class_name: "AndroidSession";
    id: string;
    name: string | null;
    agent_session_id: string | null;
    attached_label: string | null;
    state: string;
    status_message: string | null;
    step: string | null;
    step_target: string | null;
    download_done: number | null;
    download_total: number | null;
    width: number;
    height: number;
    bitrate: number;
    framerate: number;
    is_alive: boolean;
    is_streaming: boolean;
    whep_url: string | null;
}

export class AndroidSessionStore {
    readonly _entity_class_name = "AndroidSession" as const;
    id: string;
    name: string | null;
    agent_session_id: string | null;
    attached_label: string | null;
    state: string;
    status_message: string | null;
    step: string | null;
    step_target: string | null;
    download_done: number | null;
    download_total: number | null;
    width: number;
    height: number;
    bitrate: number;
    framerate: number;
    is_alive: boolean;
    is_streaming: boolean;
    whep_url: string | null;
    private _transport: AgentTransport;
    private _chainPath: string[];

    constructor(data: AndroidSessionData, transport: AgentTransport, chainPath: string[] = []) {
        this._transport = transport;
        this._chainPath = chainPath;
        this.id = wrapEntity(data.id, transport, [...chainPath, "id"]);
        this.name = wrapEntity(data.name, transport, [...chainPath, "name"]) ?? null;
        this.agent_session_id = wrapEntity(data.agent_session_id, transport, [...chainPath, "agent_session_id"]) ?? null;
        this.attached_label = wrapEntity(data.attached_label, transport, [...chainPath, "attached_label"]) ?? null;
        this.state = wrapEntity(data.state, transport, [...chainPath, "state"]);
        this.status_message = wrapEntity(data.status_message, transport, [...chainPath, "status_message"]) ?? null;
        this.step = wrapEntity(data.step, transport, [...chainPath, "step"]) ?? null;
        this.step_target = wrapEntity(data.step_target, transport, [...chainPath, "step_target"]) ?? null;
        this.download_done = wrapEntity(data.download_done, transport, [...chainPath, "download_done"]) ?? null;
        this.download_total = wrapEntity(data.download_total, transport, [...chainPath, "download_total"]) ?? null;
        this.width = wrapEntity(data.width, transport, [...chainPath, "width"]);
        this.height = wrapEntity(data.height, transport, [...chainPath, "height"]);
        this.bitrate = wrapEntity(data.bitrate, transport, [...chainPath, "bitrate"]);
        this.framerate = wrapEntity(data.framerate, transport, [...chainPath, "framerate"]);
        this.is_alive = wrapEntity(data.is_alive, transport, [...chainPath, "is_alive"]);
        this.is_streaming = wrapEntity(data.is_streaming, transport, [...chainPath, "is_streaming"]);
        this.whep_url = wrapEntity(data.whep_url, transport, [...chainPath, "whep_url"]) ?? null;
        makeObservable(this, {
            id: observable,
            name: observable,
            agent_session_id: observable,
            attached_label: observable,
            state: observable,
            status_message: observable,
            step: observable,
            step_target: observable,
            download_done: observable,
            download_total: observable,
            width: observable,
            height: observable,
            bitrate: observable,
            framerate: observable,
            is_alive: observable,
            is_streaming: observable,
            whep_url: observable,
        });
    }

    applyPatch(op: JsonPatchOp): void {
        applyJsonPatch(this, op);
    }

    async set_quality(bitrate: any, framerate: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "set_quality", [bitrate, framerate], {});
    }

    async start_streaming(): Promise<any> {
        return callRpc(this._transport, this._chainPath, "start_streaming", [], {});
    }

    async prolong_stream(): Promise<any> {
        return callRpc(this._transport, this._chainPath, "prolong_stream", [], {});
    }

    async stop_streaming(): Promise<any> {
        return callRpc(this._transport, this._chainPath, "stop_streaming", [], {});
    }

    async mouse_move(x: any, y: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "mouse_move", [x, y], {});
    }

    async mouse_button(button: any, pressed: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "mouse_button", [button, pressed], {});
    }

    async scroll(dy: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "scroll", [dy], {});
    }

    async key(keysym: any, pressed: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "key", [keysym, pressed], {});
    }

    async insert_text(text: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "insert_text", [text], {});
    }

    async screenshot(): Promise<any> {
        return callRpc(this._transport, this._chainPath, "screenshot", [], {});
    }

    async back(): Promise<any> {
        return callRpc(this._transport, this._chainPath, "back", [], {});
    }

    async home(): Promise<any> {
        return callRpc(this._transport, this._chainPath, "home", [], {});
    }

    async recents(): Promise<any> {
        return callRpc(this._transport, this._chainPath, "recents", [], {});
    }

    async rotate(): Promise<any> {
        return callRpc(this._transport, this._chainPath, "rotate", [], {});
    }
}

registerEntity("AndroidSession", AndroidSessionStore);
