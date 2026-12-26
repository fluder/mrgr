import { makeAutoObservable } from "mobx";

const FIELD = "allow_agent_manage";

// The switch "Allow agents to manage" of the open environment. The click is kept apart from the engine
// settings: a change of the engine type clears those, and the field is sent only when the user set it.
export class AgentManageSwitchStore {
    // undefined = not clicked
    clicked: boolean | undefined = undefined;

    constructor() {
        makeAutoObservable(this);
    }

    reset(clicked?: boolean) {
        this.clicked = clicked;
    }

    click(value: boolean) {
        this.clicked = value;
    }

    // What the form sends: without the field unless clicked, the server then keeps what it has.
    settingsToSend(formSettings: Record<string, any>): Record<string, any> {
        const { [FIELD]: _, ...rest } = formSettings;
        return this.clicked === undefined ? rest : { ...rest, [FIELD]: this.clicked };
    }

    // Whether a stored environment was never set, so it follows the switch for task folder deploys.
    neverSet(storedSettings: Record<string, any>): boolean {
        return this.clicked === undefined && storedSettings[FIELD] == null;
    }

    // What counts for a stored environment: `agentsManage` is the switch as the agent reads it.
    allowed(agentsManage: boolean, storedSettings: Record<string, any>, formSettings: Record<string, any>): boolean {
        return this.clicked ?? (this.neverSet(storedSettings) ? !!formSettings.allow_worktree_deploy : agentsManage);
    }
}
