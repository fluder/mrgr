import React, { PropsWithChildren } from 'react';
import { classNames } from './base';
import { HTMLElementProps, IPaneConfigs } from './types';


export default function SplitPane({
    children,
    style,
    className,
    role,
    title
}: PropsWithChildren<HTMLElementProps & IPaneConfigs>) {
    return (
        <div
            role={role}
            title={title}
            className={classNames("split__pane", className)}
            style={style}
        >
            {children}
        </div>
    );
}
