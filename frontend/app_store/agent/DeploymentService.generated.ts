// GENERATED FILE -- do not edit by hand.
// Regenerate with `npm run codegen:stores` (see frontend/package.json).
// Source: agent.app.deployment.deployment_service.DeploymentService

import { makeObservable, observable } from "mobx";
import { applyJsonPatch, JsonPatchOp } from "@/app_store/rpc/json_patch";
import { AgentTransport, callRpc } from "@/app_store/rpc/rpc";
import { registerEntity, wrapEntity } from "@/app_store/rpc/entity";

export interface DeploymentServiceData {
    // Stamped onto every @observable model's dump at runtime (see
    // common._ObservableMixin._serialize_with_tag) -- tells wrapEntity which
    // generated Store class this value belongs to. Never sent by a client.
    _entity_class_name: "DeploymentService";
    name: string;
    status: string;
    source: string;
    failed_source: string;
    unfinished_source: string;
}

export class DeploymentServiceStore {
    readonly _entity_class_name = "DeploymentService" as const;
    name: string;
    status: string;
    source: string;
    failed_source: string;
    unfinished_source: string;
    private _transport: AgentTransport;
    private _chainPath: string[];

    constructor(data: DeploymentServiceData, transport: AgentTransport, chainPath: string[] = []) {
        this._transport = transport;
        this._chainPath = chainPath;
        this.name = wrapEntity(data.name, transport, [...chainPath, "name"]);
        this.status = wrapEntity(data.status, transport, [...chainPath, "status"]);
        this.source = wrapEntity(data.source, transport, [...chainPath, "source"]);
        this.failed_source = wrapEntity(data.failed_source, transport, [...chainPath, "failed_source"]);
        this.unfinished_source = wrapEntity(data.unfinished_source, transport, [...chainPath, "unfinished_source"]);
        makeObservable(this, {
            name: observable,
            status: observable,
            source: observable,
            failed_source: observable,
            unfinished_source: observable,
        });
    }

    applyPatch(op: JsonPatchOp): void {
        applyJsonPatch(this, op);
    }

    async deploy(): Promise<any> {
        return callRpc(this._transport, this._chainPath, "deploy", [], {});
    }

    async stop(): Promise<any> {
        return callRpc(this._transport, this._chainPath, "stop", [], {});
    }

    async restart(): Promise<any> {
        return callRpc(this._transport, this._chainPath, "restart", [], {});
    }

    async follow_logs(lines?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "follow_logs", [lines], {});
    }

    async logs(lines?: any, follow?: any, for_seconds?: any): Promise<any> {
        return callRpc(this._transport, this._chainPath, "logs", [lines, follow, for_seconds], {});
    }
}

registerEntity("DeploymentService", DeploymentServiceStore);
