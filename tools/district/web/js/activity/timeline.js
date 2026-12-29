/** Pointer and keyboard timeline state machine. */
class TimelineController extends EventTarget {
	static dragThreshold = 4;
	/** @param {HTMLElement} element @param {{from:number,to:number}} window */
	constructor(element, window) {
		super();
		this.element = element;
		this.window = window;
		this.mode = "idle";
		this.startX = 0;
		this.startTime = window.from;
		this.rect = element.getBoundingClientRect();
		/** @type {(event:PointerEvent)=>void} */
		this.onDown = event => this.pointerDown(event);
		/** @type {(event:PointerEvent)=>void} */
		this.onMove = event => this.pointerMove(event);
		/** @type {(event:PointerEvent)=>void} */
		this.onUp = event => this.pointerUp(event);
	}
	mount() {
		this.element.addEventListener("pointerdown", this.onDown);
		this.element.addEventListener("pointermove", this.onMove);
		this.element.addEventListener("pointerup", this.onUp);
	}
	destroy() {
		this.element.removeEventListener("pointerdown", this.onDown);
		this.element.removeEventListener("pointermove", this.onMove);
		this.element.removeEventListener("pointerup", this.onUp);
	}
	/**
	 * Map a horizontal pointer position to a timestamp in the window.
	 * @param {number} clientX Pointer X coordinate in client space.
	 * @returns {number} Timestamp in milliseconds at that position.
	 */
	timeAt(clientX) {
		const ratio = Math.max(0, Math.min(1, (clientX - this.rect.left) / Math.max(1, this.rect.width)));
		return Math.round(this.window.from + ratio * (this.window.to - this.window.from));
	}
	/**
	 * Begin tracking a pointer press on the timeline.
	 * @param {PointerEvent} event Pointer-down event.
	 */
	pointerDown(event) {
		this.rect = this.element.getBoundingClientRect();
		this.mode = "pressed";
		this.startX = event.clientX;
		this.startTime = this.timeAt(event.clientX);
		this.element.setPointerCapture(event.pointerId);
	}
	/**
	 * Update the selection while a pointer drags across the timeline.
	 * @param {PointerEvent} event Pointer-move event.
	 */
	pointerMove(event) {
		if (this.mode === "pressed" && Math.abs(event.clientX - this.startX) >= TimelineController.dragThreshold) this.mode = "dragging";
		if (this.mode === "dragging") this.emit({kind: "span", from: Math.min(this.startTime, this.timeAt(event.clientX)), to: Math.max(this.startTime, this.timeAt(event.clientX))});
	}
	/**
	 * Finish a press or drag and emit the resulting selection.
	 * @param {PointerEvent} event Pointer-up event.
	 */
	pointerUp(event) {
		if (this.mode === "pressed") this.emit({kind: "cursor", at: this.timeAt(event.clientX)});
		this.mode = "idle";
	}
	/**
	 * Dispatch a timeline-change event to listeners.
	 * @param {import("./model.js").TimelineSelection} detail New timeline selection.
	 */
	emit(detail) {
		this.dispatchEvent(new CustomEvent("timeline-change", {detail}));
	}
}
export {TimelineController};
