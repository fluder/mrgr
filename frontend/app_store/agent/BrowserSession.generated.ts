// GENERATED FILE -- do not edit by hand.
// Regenerate with `npm run codegen:stores` (see frontend/package.json).
// Source: agent.app.browser.browser_session.BrowserSession

import { makeObservable, observable } from "mobx";
import { applyJsonPatch, JsonPatchOp } from "@/app_store/rpc/json_patch";
import { AgentTransport, callRpc } from "@/app_store/rpc/rpc";
import { registerEntity, wrapEntity } from "@/app_store/rpc/entity";

export interface BrowserSessionData {
    // Stamped onto every @observable model's dump at runtime (see
    // common._ObservableMixin._serialize_with_tag) -- tells wrapEntity which
    // generated Store class this value belongs to. Never sent by a client.
    _entity_class_name: "BrowserSession";
    id: string;
    cwd: string | null;
    current_url: string | null;
    width: number;
    height: number;
    bitrate: number;
    framerate: number;
    refresh_rate: number;
    is_alive: boolean;
    is_streaming: boolean;
    opened_while_loading: boolean;
    whep_url: string | null;
    small_whep_url: string | null;
    devtools_open: boolean;
    network_log: Record<string, unknown>[];
    console_log: Record<string, unknown>[];
    css_cursor: string;
    focus_editable: boolean;
    has_selection: boolean;
    name: string | null;
    attached_session_id: string | null;
    attached_label: string | null;
    owner: string | null;
    owner_session_id: string | null;
    card_shown_at: number | null;
}

export class BrowserSessionStore {
    readonly _entity_class_name = "BrowserSession" as const;
    id: string;
    cwd: string | null;
    current_url: string | null;
    width: number;
    height: number;
    bitrate: number;
    framerate: number;
    refresh_rate: number;
    is_alive: boolean;
    is_streaming: boolean;
    opened_while_loading: boolean;
    whep_url: string | null;
    small_whep_url: string | null;
    devtools_open: boolean;
    network_log: Record<string, unknown>[];
    console_log: Record<string, unknown>[];
    css_cursor: string;
    focus_editable: boolean;
    has_selection: boolean;
    name: string | null;
    attached_session_id: string | null;
    attached_label: string | null;
    owner: string | null;
    owner_session_id: string | null;
    card_shown_at: number | null;
    private _transport: AgentTransport;
    private _chainPath: string[];

    constructor(data: BrowserSessionData, transport: AgentTransport, chainPath: string[] = []) {
        this._transport = transport;
        this._chainPath = chainPath;
        this.id = wrapEntity(data.id, transport, [...chainPath, "id"]);
        this.cwd = wrapEntity(data.cwd, transport, [...chainPath, "cwd"]) ?? null;
        this.current_url = wrapEntity(data.current_url, transport, [...chainPath, "current_url"]) ?? null;
        this.width = wrapEntity(data.width, transport, [...chainPath, "width"]);
        this.height = wrapEntity(data.height, transport, [...chainPath, "height"]);
        this.bitrate = wrapEntity(data.bitrate, transport, [...chainPath, "bitrate"]);
        this.framerate = wrapEntity(data.framerate, transport, [...chainPath, "framerate"]);
        this.refresh_rate = wrapEntity(data.refresh_rate, transport, [...chainPath, "refresh_rate"]);
        this.is_alive = wrapEntity(data.is_alive, transport, [...chainPath, "is_alive"]);
        this.is_streaming = wrapEntity(data.is_streaming, transport, [...chainPath, "is_streaming"]);
        this.opened_while_loading = wrapEntity(data.opened_while_loading, transport, [...chainPath, "opened_while_loading"]);
        this.whep_url = wrapEntity(data.whep_url, transport, [...chainPath, "whep_url"]) ?? null;
        this.small_whep_url = wrapEntity(data.small_whep_url, transport, [...chainPath, "small_whep_url"]) ?? null;
        this.devtools_open = wrapEntity(data.devtools_open, transport, [...chainPath, "devtools_open"]);
        this.network_log = wrapEntity(data.network_log, transport, [...chainPath, "network_log"]);
        this.console_log = wrapEntity(data.console_log, transport, [...chainPath, "console_log"]);
        this.css_cursor = wrapEntity(data.css_cursor, transport, [...chainPath, "css_cursor"]);
        this.focus_editable = wrapEntity(data.focus_editable, transport, [...chainPath, "focus_editable"]);
        this.has_selection = wrapEntity(data.has_selection, transport, [...chainPath, "has_selection"]);
        this.name = wrapEntity(data.name, transport, [...chainPath, "name"]) ?? null;
        this.attached_session_id = wrapEntity(data.attached_session_id, transport, [...chainPath, "attached_session_id"]) ?? null;
        this.attached_label = wrapEntity(data.attached_label, transport, [...chainPath, "attached_label"]) ?? null;
        this.owner = wrapEntity(data.owner, transport, [...chainPath, "owner"]) ?? null;
        this.owner_session_id = wrapEntity(data.owner_session_id, transport, [...chainPath, "owner_session_id"]) ?? null;
        this.card_shown_at = wrapEntity(data.card_shown_at, transport, [...chainPath, "card_shown_at"]) ?? null;
        makeObservable(this, {
            id: observable,
            cwd: observable,
            current_url: observable,
            width: observable,
            height: observable,
            bitrate: observable,
            framerate: observable,
            refresh_rate: observable,
            is_alive: observable,
            is_streaming: observable,
            opened_while_loading: observable,
            whep_url: observable,
            small_whep_url: observable,
            devtools_open: observable,
            network_log: observable,
            console_log: observable,
            css_cursor: observable,
            focus_editable: observable,
            has_selection: observable,
            name: observable,
            attached_session_id: observable,
            attached_label: observable,
            owner: observable,
            owner_session_id: observable,
            card_shown_at: observable,
        });
    }

    applyPatch(op: JsonPatchOp): void {
        applyJsonPatch(this, op);
    }

    async attach_session(session_id: any, label?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "attach_session", [session_id, label], {});
    }

    async attach_jail(jail_id: any, label: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "attach_jail", [jail_id, label], {});
    }

    async detach(): Promise<any> {
        return callRpc(this._transport, this._chainPath, "detach", [], {});
    }

    async attachment(): Promise<any> {
        return callRpc(this._transport, this._chainPath, "attachment", [], {});
    }

    async cdp_connect(port: any, token: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "cdp_connect", [port, token], {});
    }

    async navigate(url: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "navigate", [url], {});
    }

    async resize(width: any, height: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "resize", [width, height], {});
    }

    async set_quality(bitrate: any, framerate: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "set_quality", [bitrate, framerate], {});
    }

    async set_refresh_rate(rate: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "set_refresh_rate", [rate], {});
    }

    async start_streaming(): Promise<any> {
        return callRpc(this._transport, this._chainPath, "start_streaming", [], {});
    }

    async prolong_stream(): Promise<any> {
        return callRpc(this._transport, this._chainPath, "prolong_stream", [], {});
    }

    async prolong_small_stream(): Promise<any> {
        return callRpc(this._transport, this._chainPath, "prolong_small_stream", [], {});
    }

    async stop_streaming(): Promise<any> {
        return callRpc(this._transport, this._chainPath, "stop_streaming", [], {});
    }

    async mouse_move(x: any, y: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "mouse_move", [x, y], {});
    }

    async mouse_button(button: any, pressed: any, session?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "mouse_button", [button, pressed, session], {});
    }

    async scroll(dy: any, dx?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "scroll", [dy, dx], {});
    }

    async key(keysym: any, pressed: any, session?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "key", [keysym, pressed, session], {});
    }

    async key_tap(keysym: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "key_tap", [keysym], {});
    }

    async insert_text(text: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "insert_text", [text], {});
    }

    async get_clipboard(): Promise<any> {
        return callRpc(this._transport, this._chainPath, "get_clipboard", [], {});
    }

    async screenshot(): Promise<any> {
        return callRpc(this._transport, this._chainPath, "screenshot", [], {});
    }

    async downloads(): Promise<any> {
        return callRpc(this._transport, this._chainPath, "downloads", [], {});
    }

    async download(url: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "download", [url], {});
    }

    async upload_files(selector: any, names: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "upload_files", [selector, names], {});
    }

    async drop_files(selector: any, names: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "drop_files", [selector, names], {});
    }

    async wheel(x: any, y: any, dx: any, dy: any, steps: any, duration_ms: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "wheel", [x, y, dx, dy, steps, duration_ms], {});
    }

    async touchpad(x: any, y: any, dx: any, dy: any, speed: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "touchpad", [x, y, dx, dy, speed], {});
    }

    async touch_start(x: any, y: any, session?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "touch_start", [x, y, session], {});
    }

    async touch_move(x: any, y: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "touch_move", [x, y], {});
    }

    async touch_end(): Promise<any> {
        return callRpc(this._transport, this._chainPath, "touch_end", [], {});
    }

    async touch_cancel(): Promise<any> {
        return callRpc(this._transport, this._chainPath, "touch_cancel", [], {});
    }

    async hit_test(x: any, y: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "hit_test", [x, y], {});
    }

    async get_console_log(): Promise<any> {
        return callRpc(this._transport, this._chainPath, "get_console_log", [], {});
    }

    async get_network_log(): Promise<any> {
        return callRpc(this._transport, this._chainPath, "get_network_log", [], {});
    }

    async toggle_devtools(): Promise<any> {
        return callRpc(this._transport, this._chainPath, "toggle_devtools", [], {});
    }

    async execute_js(expression: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "execute_js", [expression], {});
    }

    async clear_console(): Promise<any> {
        return callRpc(this._transport, this._chainPath, "clear_console", [], {});
    }

    async clear_network_log(): Promise<any> {
        return callRpc(this._transport, this._chainPath, "clear_network_log", [], {});
    }
}

registerEntity("BrowserSession", BrowserSessionStore);
