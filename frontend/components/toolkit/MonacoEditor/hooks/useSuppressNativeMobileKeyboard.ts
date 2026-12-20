import { useEffect, MutableRefObject } from 'react';
import { suppressNativeMobileKeyboard } from '@/utils/suppress_native_mobile_keyboard';

export function useSuppressNativeMobileKeyboard(
    containerRef: MutableRefObject<HTMLDivElement | null>,
    isTouch: boolean,
) {
    useEffect(() => {
        if (!isTouch) return;
        return suppressNativeMobileKeyboard(containerRef.current!);
    }, []);
}
