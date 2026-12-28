// GENERATED FILE -- do not edit by hand.
// Regenerate with `npm run codegen:stores` (see frontend/package.json).
// Source: agent.app.clone_catalog.CloneJob

import { makeObservable, observable } from "mobx";
import { applyJsonPatch, JsonPatchOp } from "@/app_store/rpc/json_patch";
import { AgentTransport, callRpc } from "@/app_store/rpc/rpc";
import { registerEntity, wrapEntity } from "@/app_store/rpc/entity";

export interface CloneJobData {
    // Stamped onto every @observable model's dump at runtime (see
    // common._ObservableMixin._serialize_with_tag) -- tells wrapEntity which
    // generated Store class this value belongs to. Never sent by a client.
    _entity_class_name: "CloneJob";
    id: string;
    repo_url: string;
    status: string;
    phase: string;
    progress: number | null;
    error: string | null;
}

export class CloneJobStore {
    readonly _entity_class_name = "CloneJob" as const;
    id: string;
    repo_url: string;
    status: string;
    phase: string;
    progress: number | null;
    error: string | null;
    private _transport: AgentTransport;
    private _chainPath: string[];

    constructor(data: CloneJobData, transport: AgentTransport, chainPath: string[] = []) {
        this._transport = transport;
        this._chainPath = chainPath;
        this.id = wrapEntity(data.id, transport, [...chainPath, "id"]);
        this.repo_url = wrapEntity(data.repo_url, transport, [...chainPath, "repo_url"]);
        this.status = wrapEntity(data.status, transport, [...chainPath, "status"]);
        this.phase = wrapEntity(data.phase, transport, [...chainPath, "phase"]);
        this.progress = wrapEntity(data.progress, transport, [...chainPath, "progress"]) ?? null;
        this.error = wrapEntity(data.error, transport, [...chainPath, "error"]) ?? null;
        makeObservable(this, {
            id: observable,
            repo_url: observable,
            status: observable,
            phase: observable,
            progress: observable,
            error: observable,
        });
    }

    applyPatch(op: JsonPatchOp): void {
        applyJsonPatch(this, op);
    }

    async cancel(): Promise<any> {
        return callRpc(this._transport, this._chainPath, "cancel", [], {});
    }

    async claim(): Promise<any> {
        return callRpc(this._transport, this._chainPath, "claim", [], {});
    }
}

registerEntity("CloneJob", CloneJobStore);
