/** Move a shared inspector into a native modal on narrow screens. */
class InspectorSheet {
	/**
	 * @param {Document} doc Host document.
	 * @param {{dialog:string,content:string,slot:string,host:string}} ids Adapter-owned element identifiers.
	 */
	constructor(doc, ids) {
		const dialog = doc.getElementById(ids.dialog);
		this.dialog = typeof HTMLDialogElement !== "undefined" && dialog instanceof HTMLDialogElement ? dialog : null;
		this.content = doc.getElementById(ids.content);
		this.slot = doc.getElementById(ids.slot);
		this.host = doc.getElementById(ids.host);
		this.media = doc.defaultView?.matchMedia("(width < 1100px)") ?? null;
		this.dialog?.addEventListener("close", () => {
			if (this.host && this.slot) this.slot.append(this.host);
			if (this.dialog) this.dialog.returnValue = "";
		});
		this.media?.addEventListener("change", () => {
			if (!this.media?.matches && this.dialog?.open) this.dialog.close();
		});
	}
	/**
	 * Open the native sheet when the viewport cannot hold both panes.
	 * @returns {void} Native dialog owns focus containment and return.
	 */
	show() {
		if (!this.media?.matches || !this.dialog || !this.host || !this.content || this.dialog.open) return;
		this.content.append(this.host);
		this.dialog.showModal();
	}
}
export {InspectorSheet};
