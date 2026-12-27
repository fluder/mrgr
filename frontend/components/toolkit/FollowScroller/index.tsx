import React, { useEffect, useRef } from 'react';
import { useInputEvent } from '@/components/toolkit/InputProvider';
import { follow, FollowAdapter } from './follow';
import './s.follow_scroller.css';

export type { FollowAdapter } from './follow';

/** Lets the browser scroll a component that does its own scrolling: the component stays in view inside a
 *  native scroller as large as its content and follows it. Wheel events do not reach the component. */
export function FollowScroller({ adapter, children }: { adapter: FollowAdapter | null; children: React.ReactNode }) {
    const viewportRef = useRef<HTMLDivElement>(null);
    const spacerRef = useRef<HTMLDivElement>(null);
    const stickyRef = useRef<HTMLDivElement>(null);

    useEffect(() => {
        if (!adapter) return;
        return follow(viewportRef.current!, spacerRef.current!, stickyRef.current!, adapter);
    }, [adapter]);

    useInputEvent('scroll', e => {
        if (!adapter || e.source === 'touch') return;
        const target = e.startTarget;
        // Alt+wheel stays with the component, which cancels it: some browsers navigate history on it.
        if (e.modifiers?.alt || (target && adapter.scrollsItself(target))) return;
        // With nothing to scroll that way the browser could take a sideways swipe as "back": cancel it.
        const range = adapter.scrollRange();
        if (range.x <= 0 && (range.y <= 0 || Math.abs(e.dx) > Math.abs(e.dy))) return true;
        return 'native';
    }, [adapter], { target: viewportRef });

    return (
        <div className="follow_scroller">
            <div ref={viewportRef} className="follow_scroller__viewport">
                <div ref={spacerRef} className="follow_scroller__spacer">
                    <div ref={stickyRef} className="follow_scroller__sticky">{children}</div>
                </div>
            </div>
        </div>
    );
}
