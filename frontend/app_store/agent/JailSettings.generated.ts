// GENERATED FILE -- do not edit by hand.
// Regenerate with `npm run codegen:stores` (see frontend/package.json).
// Source: agent.app.jail_settings.JailSettings

import { makeObservable, observable } from "mobx";
import { applyJsonPatch, JsonPatchOp } from "@/app_store/rpc/json_patch";
import { AgentTransport, callRpc } from "@/app_store/rpc/rpc";
import { registerEntity, wrapEntity } from "@/app_store/rpc/entity";
import { JailEngineInfoData, JailEngineInfoStore } from "./JailEngineInfo.generated";

export interface JailSettingsData {
    // Stamped onto every @observable model's dump at runtime (see
    // common._ObservableMixin._serialize_with_tag) -- tells wrapEntity which
    // generated Store class this value belongs to. Never sent by a client.
    _entity_class_name: "JailSettings";
    engine: string;
    default_engine: string;
    effective_engine: string;
    error: string;
    engines: Record<string, JailEngineInfoData>;
}

export class JailSettingsStore {
    readonly _entity_class_name = "JailSettings" as const;
    engine: string;
    default_engine: string;
    effective_engine: string;
    error: string;
    engines: Record<string, JailEngineInfoStore>;
    private _transport: AgentTransport;
    private _chainPath: string[];

    constructor(data: JailSettingsData, transport: AgentTransport, chainPath: string[] = []) {
        this._transport = transport;
        this._chainPath = chainPath;
        this.engine = wrapEntity(data.engine, transport, [...chainPath, "engine"]);
        this.default_engine = wrapEntity(data.default_engine, transport, [...chainPath, "default_engine"]);
        this.effective_engine = wrapEntity(data.effective_engine, transport, [...chainPath, "effective_engine"]);
        this.error = wrapEntity(data.error, transport, [...chainPath, "error"]);
        this.engines = Object.fromEntries(
            Object.entries(data.engines ?? {}).map(([key, val]) => [
                key, wrapEntity(val, transport, [...chainPath, "engines", key]),
            ])
        ) as Record<string, JailEngineInfoStore>;
        makeObservable(this, {
            engine: observable,
            default_engine: observable,
            effective_engine: observable,
            error: observable,
            engines: observable,
        });
    }

    applyPatch(op: JsonPatchOp): void {
        applyJsonPatch(this, op);
    }

    async refresh(): Promise<any> {
        return callRpc(this._transport, this._chainPath, "refresh", [], {});
    }

    async set_engine(engine?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "set_engine", [engine], {});
    }
}

registerEntity("JailSettings", JailSettingsStore);
