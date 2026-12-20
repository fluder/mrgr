// GENERATED FILE -- do not edit by hand.
// Regenerate with `npm run codegen:errors` (see frontend/package.json).
// Source: agent.shared.types.repository.ChainConflictError

import { RpcError, registerRpcError } from "@/app_store/rpc_error";

// Wire shape of this error: `code` discriminates the type, `message` is the
// human-readable text, and the remaining keys are the exception's own fields.
// A type alias, not an interface: it must be assignable to RpcError's Record<string, unknown> detail.
// `code` and `message` belong to the base; an exception field of the same name is that one.
export type ChainConflictErrorData = {
    code: "ChainConflictError";
    message: string;
    changes: Record<string, unknown>[];
    hint: string;
};

export class ChainConflictError extends RpcError {
    readonly code = "ChainConflictError" as const;
    readonly changes: Record<string, unknown>[];
    readonly hint: string;

    constructor(data: ChainConflictErrorData) {
        super(data.code, data.message, data);
        this.changes = data.changes;
        this.hint = data.hint;
    }
}

registerRpcError("ChainConflictError", ChainConflictError);
