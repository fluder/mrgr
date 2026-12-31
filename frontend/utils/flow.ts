import { isFlowCancellationError } from "mobx";

/** Async functions are built as MobX flows (.babelrc), so cancel() rejects their promise with
 * FLOW_CANCELLED. Wrap the start of a flow that gets cancelled: only that error is swallowed,
 * any other one stays uncaught. Returns the flow's own promise, which keeps cancel(). */
export function ignoreCancel<T extends Promise<unknown>>(flow: T): T {
    flow.catch((e) => { if (!isFlowCancellationError(e)) throw e; });
    return flow;
}
