import { initComponentStore } from "@/utils/mobx";
import { appStore } from "@/app_store";

export class AgentSetupStore {
    // The set up steps, folded away on the offline screen.
    isSetupOpen: boolean = false;

    constructor() {
        initComponentStore(this);
    }

    get isOffline(): boolean {
        return appStore.agent.agentState === "offline";
    }

    // The agent has answered; the screen goes away once its state is here.
    get isOpening(): boolean {
        return appStore.agent.isConnected;
    }

    toggleSetup() {
        this.isSetupOpen = !this.isSetupOpen;
    }
}
