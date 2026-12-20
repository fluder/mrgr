// GENERATED FILE -- do not edit by hand.
// Regenerate with `npm run codegen:errors` (see frontend/package.json).
// Source: agent.shared.types.repository.ResolveOpenError

import { RpcError, registerRpcError } from "@/app_store/rpc_error";

// Wire shape of this error: `code` discriminates the type, `message` is the
// human-readable text, and the remaining keys are the exception's own fields.
// A type alias, not an interface: it must be assignable to RpcError's Record<string, unknown> detail.
// `code` and `message` belong to the base; an exception field of the same name is that one.
export type ResolveOpenErrorData = {
    code: "ResolveOpenError";
    message: string;
    change_id: string;
    title: string;
};

export class ResolveOpenError extends RpcError {
    readonly code = "ResolveOpenError" as const;
    readonly change_id: string;
    readonly title: string;

    constructor(data: ResolveOpenErrorData) {
        super(data.code, data.message, data);
        this.change_id = data.change_id;
        this.title = data.title;
    }
}

registerRpcError("ResolveOpenError", ResolveOpenError);
