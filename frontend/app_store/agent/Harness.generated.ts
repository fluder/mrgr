// GENERATED FILE -- do not edit by hand.
// Regenerate with `npm run codegen:stores` (see frontend/package.json).
// Source: agent.app.harness.harness.Harness

import { makeObservable, observable } from "mobx";
import { applyJsonPatch, JsonPatchOp } from "@/app_store/rpc/json_patch";
import { AgentTransport, callRpc } from "@/app_store/rpc/rpc";
import { registerEntity, wrapEntity } from "@/app_store/rpc/entity";
import { HarnessInfoData, HarnessInfoStore } from "./HarnessInfo.generated";
import { AgentOptionData } from "./AgentOption.generated";
import { HarnessAuthMethodData } from "./HarnessAuthMethod.generated";
import { TerminalSessionData, TerminalSessionStore } from "./TerminalSession.generated";
import { BrowserSessionData, BrowserSessionStore } from "./BrowserSession.generated";

export interface HarnessData {
    // Stamped onto every @observable model's dump at runtime (see
    // common._ObservableMixin._serialize_with_tag) -- tells wrapEntity which
    // generated Store class this value belongs to. Never sent by a client.
    _entity_class_name: "Harness";
    info: HarnessInfoData;
    env: Record<string, string>;
    status: string;
    status_message: string | null;
    models: AgentOptionData[];
    efforts: AgentOptionData[];
    current_model: string | null;
    auth_methods: HarnessAuthMethodData[];
    default_auth_method: string | null;
    auth_method: string | null;
    auth_terminal: TerminalSessionData | null;
    auth_browser: BrowserSessionData | null;
}

export class HarnessStore {
    readonly _entity_class_name = "Harness" as const;
    info: HarnessInfoStore;
    env: Record<string, string>;
    status: string;
    status_message: string | null;
    models: AgentOptionData[];
    efforts: AgentOptionData[];
    current_model: string | null;
    auth_methods: HarnessAuthMethodData[];
    default_auth_method: string | null;
    auth_method: string | null;
    auth_terminal: TerminalSessionStore | null;
    auth_browser: BrowserSessionStore | null;
    private _transport: AgentTransport;
    private _chainPath: string[];

    constructor(data: HarnessData, transport: AgentTransport, chainPath: string[] = []) {
        this._transport = transport;
        this._chainPath = chainPath;
        this.info = wrapEntity(data.info, transport, [...chainPath, "info"]);
        this.env = wrapEntity(data.env, transport, [...chainPath, "env"]);
        this.status = wrapEntity(data.status, transport, [...chainPath, "status"]);
        this.status_message = wrapEntity(data.status_message, transport, [...chainPath, "status_message"]) ?? null;
        this.models = wrapEntity(data.models, transport, [...chainPath, "models"]);
        this.efforts = wrapEntity(data.efforts, transport, [...chainPath, "efforts"]);
        this.current_model = wrapEntity(data.current_model, transport, [...chainPath, "current_model"]) ?? null;
        this.auth_methods = wrapEntity(data.auth_methods, transport, [...chainPath, "auth_methods"]);
        this.default_auth_method = wrapEntity(data.default_auth_method, transport, [...chainPath, "default_auth_method"]) ?? null;
        this.auth_method = wrapEntity(data.auth_method, transport, [...chainPath, "auth_method"]) ?? null;
        this.auth_terminal = wrapEntity(data.auth_terminal, transport, [...chainPath, "auth_terminal"]) ?? null;
        this.auth_browser = wrapEntity(data.auth_browser, transport, [...chainPath, "auth_browser"]) ?? null;
        makeObservable(this, {
            info: observable,
            env: observable,
            status: observable,
            status_message: observable,
            models: observable,
            efforts: observable,
            current_model: observable,
            auth_methods: observable,
            default_auth_method: observable,
            auth_method: observable,
            auth_terminal: observable,
            auth_browser: observable,
        });
    }

    applyPatch(op: JsonPatchOp): void {
        applyJsonPatch(this, op);
    }

    async reset(): Promise<any> {
        return callRpc(this._transport, this._chainPath, "reset", [], {});
    }

    async check(): Promise<any> {
        return callRpc(this._transport, this._chainPath, "check", [], {});
    }

    async authenticate(method_id?: any, width?: any, height?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "authenticate", [method_id, width, height], {});
    }

    async close_auth(): Promise<any> {
        return callRpc(this._transport, this._chainPath, "close_auth", [], {});
    }

    async set_env(name: any, value: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "set_env", [name, value], {});
    }

    async delete_env(name: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "delete_env", [name], {});
    }
}

registerEntity("Harness", HarnessStore);
