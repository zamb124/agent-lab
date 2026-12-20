/** Один замер и обновление на кадр независимо от частоты событий указателя. */
export class PointerMoveFrame {
    private frame: number | null = null;
    private latest: PointerEvent | null = null;

    constructor(private readonly apply: (event: PointerEvent) => void) {}

    schedule(event: PointerEvent): void {
        this.latest = event;
        this.frame ??= requestAnimationFrame(this.run);
    }

    private readonly run = (): void => {
        const event = this.latest;
        this.latest = null;
        this.frame = null;
        if (event) this.apply(event);
    };

    flush(): void {
        if (this.frame !== null) cancelAnimationFrame(this.frame);
        this.run();
    }

    cancel(): void {
        if (this.frame !== null) cancelAnimationFrame(this.frame);
        this.frame = null;
        this.latest = null;
    }
}
