// GENERATED FILE -- do not edit by hand.
// Regenerate with `npm run codegen:stores` (see frontend/package.json).
// Source: agent.shared.types.harness.HarnessInfo

import { makeObservable, observable } from "mobx";
import { applyJsonPatch, JsonPatchOp } from "@/app_store/rpc/json_patch";
import { AgentTransport, callRpc } from "@/app_store/rpc/rpc";
import { registerEntity, wrapEntity } from "@/app_store/rpc/entity";
import { HarnessEnvVarData } from "./HarnessEnvVar.generated";

export interface HarnessInfoData {
    // Stamped onto every @observable model's dump at runtime (see
    // common._ObservableMixin._serialize_with_tag) -- tells wrapEntity which
    // generated Store class this value belongs to. Never sent by a client.
    _entity_class_name: "HarnessInfo";
    id: string;
    name: string;
    version: string;
    description: string;
    multi_provider: boolean;
    env_vars: HarnessEnvVarData[];
    notes: string | null;
}

export class HarnessInfoStore {
    readonly _entity_class_name = "HarnessInfo" as const;
    id: string;
    name: string;
    version: string;
    description: string;
    multi_provider: boolean;
    env_vars: HarnessEnvVarData[];
    notes: string | null;
    private _transport: AgentTransport;
    private _chainPath: string[];

    constructor(data: HarnessInfoData, transport: AgentTransport, chainPath: string[] = []) {
        this._transport = transport;
        this._chainPath = chainPath;
        this.id = wrapEntity(data.id, transport, [...chainPath, "id"]);
        this.name = wrapEntity(data.name, transport, [...chainPath, "name"]);
        this.version = wrapEntity(data.version, transport, [...chainPath, "version"]);
        this.description = wrapEntity(data.description, transport, [...chainPath, "description"]);
        this.multi_provider = wrapEntity(data.multi_provider, transport, [...chainPath, "multi_provider"]);
        this.env_vars = wrapEntity(data.env_vars, transport, [...chainPath, "env_vars"]);
        this.notes = wrapEntity(data.notes, transport, [...chainPath, "notes"]) ?? null;
        makeObservable(this, {
            id: observable,
            name: observable,
            version: observable,
            description: observable,
            multi_provider: observable,
            env_vars: observable,
            notes: observable,
        });
    }

    applyPatch(op: JsonPatchOp): void {
        applyJsonPatch(this, op);
    }
}

registerEntity("HarnessInfo", HarnessInfoStore);
