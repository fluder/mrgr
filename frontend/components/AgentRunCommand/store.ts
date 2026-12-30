import { makeAutoObservable } from "mobx";

export type ContainerEngine = "docker" | "podman";

// What the user chose for the setup command; one for every place that shows it.
class AgentCommandStore {
    engine: ContainerEngine = "docker";
    passSocket = true;

    constructor() {
        makeAutoObservable(this);
    }

    // The engine's name in a text.
    get engineName(): string {
        return this.engine === "docker" ? "Docker" : "Podman";
    }

    setEngine(engine: ContainerEngine) {
        this.engine = engine;
    }

    setPassSocket(pass: boolean) {
        this.passSocket = pass;
    }
}

export const agentCommandStore = new AgentCommandStore();
