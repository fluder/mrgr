// GENERATED FILE -- do not edit by hand.
// Regenerate with `npm run codegen:stores` (see frontend/package.json).
// Source: agent.app.clone_catalog.CloneCatalog

import { makeObservable, observable } from "mobx";
import { applyJsonPatch, JsonPatchOp } from "@/app_store/rpc/json_patch";
import { AgentTransport, callRpc } from "@/app_store/rpc/rpc";
import { registerEntity, wrapEntity } from "@/app_store/rpc/entity";
import { CloneJobData, CloneJobStore } from "./CloneJob.generated";

export interface CloneCatalogData {
    // Stamped onto every @observable model's dump at runtime (see
    // common._ObservableMixin._serialize_with_tag) -- tells wrapEntity which
    // generated Store class this value belongs to. Never sent by a client.
    _entity_class_name: "CloneCatalog";
    jobs: Record<string, CloneJobData>;
}

export class CloneCatalogStore {
    readonly _entity_class_name = "CloneCatalog" as const;
    jobs: Record<string, CloneJobStore>;
    private _transport: AgentTransport;
    private _chainPath: string[];

    constructor(data: CloneCatalogData, transport: AgentTransport, chainPath: string[] = []) {
        this._transport = transport;
        this._chainPath = chainPath;
        this.jobs = Object.fromEntries(
            Object.entries(data.jobs ?? {}).map(([key, val]) => [
                key, wrapEntity(val, transport, [...chainPath, "jobs", key]),
            ])
        ) as Record<string, CloneJobStore>;
        makeObservable(this, {
            jobs: observable,
        });
    }

    applyPatch(op: JsonPatchOp): void {
        applyJsonPatch(this, op);
    }
}

registerEntity("CloneCatalog", CloneCatalogStore);
