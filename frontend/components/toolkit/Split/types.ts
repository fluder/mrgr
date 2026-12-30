import React from 'react';

export interface HTMLElementProps {
    title?: string;
    style?: React.CSSProperties;
    className?: string;
    role?: string;
}

export interface IAxis {
    x: number;
    y: number;
}

export interface ICacheSizes {
    sizes: (string | number)[];
    sashPosSizes: (string | number)[];
}

export interface ISplitProps extends HTMLElementProps {
    children: JSX.Element[];
    /**
     * Should allowed to resized
     *
     * default is true
     */
    allowResize?: boolean;
    /**
     * How to split the space
     *
     * default is vertical
     */
    split?: 'vertical' | 'horizontal';
    /**
     * Only support controlled mode, so it's required
     */
    sizes: (string | number)[];
    onChange: (sizes: number[]) => void;
    onDragStart?: (e: MouseEvent) => void;
    onDragEnd?: (e: MouseEvent) => void;
    className?: string;
    sashClassName?: string;
    performanceMode?: boolean;
    /**
     * Specify the size fo resizer
     *
     * defualt size is 4px
     */
    resizerSize?: number;
    /** A closed pane is pulled open while the container has no room for its minimum */
    onNoRoom?: () => void;
}

export interface ISashProps {
    className?: string;
    style: React.CSSProperties;
    /** Position of the sash between the panes (0 = between the first two) */
    index: number;
    render: (active: boolean) => void;
    onDragStart: React.MouseEventHandler<HTMLDivElement>;
    onDragging: (e: any, index: number) => void;
    onDragEnd: React.MouseEventHandler<HTMLDivElement>;
}

export interface ISashContentProps {
    className?: string;
    type?: string;
    active?: boolean;
    children?: JSX.Element[];
}

export interface IPaneConfigs {
    maxSize?: number | string;
    minSize?: number | string;
    /**
     * When true, this pane's pixel size is preserved during parent container resize.
     * Other panes absorb the change.
     */
    pinned?: boolean;
    /** The limit of a divider drag, where it differs from `minSize` (which fits the given sizes) */
    dragMinSize?: number;
    /**
     * Dragged under `minSize` the pane closes (size 0, content stays mounted) and a grip pulls it
     * out again. A pinned one is also closed while the container has no room for it.
     */
    collapsible?: boolean;
}
