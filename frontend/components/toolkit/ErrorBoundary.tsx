import React from "react";

type Props = {
    // What to show instead of the children once one of them threw. Without it nothing is shown.
    fallback?: (error: Error, reset: () => void) => React.ReactNode;
    // A change of this value clears a caught error (e.g. the row's item changed).
    resetKey?: unknown;
    children?: React.ReactNode;
};

type State = { error: Error | null };

// A render error below this point stays here: without a boundary React 17 unmounts the whole root (blank page).
export class ErrorBoundary extends React.Component<Props, State> {
    state: State = { error: null };

    static getDerivedStateFromError(error: Error): State {
        return { error };
    }

    componentDidCatch(error: Error, info: React.ErrorInfo) {
        console.error("Render error caught by ErrorBoundary:", error, info.componentStack);
    }

    componentDidUpdate(prev: Props) {
        if (this.state.error && prev.resetKey !== this.props.resetKey) this.setState({ error: null });
    }

    reset = () => this.setState({ error: null });

    render() {
        const { error } = this.state;
        if (!error) return this.props.children;
        return this.props.fallback ? this.props.fallback(error, this.reset) : null;
    }
}
