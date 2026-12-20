import sleep from "sleep-promise";
import { Router } from "../router";
import { AgentStore } from "@/app_store/agent_store";

const PING_INTERVAL_MS = 5_000;
const PONG_TIMEOUT_MS = 30_000;

export const router = new Router<AgentStore>();
router.producer(async (ctx) => {
    while (true) {
        await sleep(PING_INTERVAL_MS);
        if (!(await ctx.checkAlive(PONG_TIMEOUT_MS))) break;
    }
});
