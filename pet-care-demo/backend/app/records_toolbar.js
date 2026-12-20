
// The enclosing OpenAdmin table supplies its selection and query cache.
function recordsToolbar(page, table, cache, busy) {
    const models = {reviews: "CallRating", accounts: "User", pets: "Pet",
                    catalog: "Service", hours: "WorkingHours", appointments: "Appointment"};
    const model = models[page.tableId.split("-")[0]];
    const selected = table.getFilteredSelectedRowModel().rows;
    async function removeSelection() {
        if (busy.value || !selected.length) return;
        const keys = selected.map(row => row.original.__actions__.find(a => a.label === "删除").params);
        if (!window.confirm("确认删除所选的 " + keys.length + " 条记录？")) return;
        busy.value = true;
        try {
            const response = await fetch("bulk-delete/" + model, {
                method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(keys)
            });
            const result = await response.json();
            if (!response.ok) throw Error(result.detail || result.message || "批量删除失败");
            table.resetRowSelection();
            await cache.invalidateQueries({queryKey: ["openadmin-data"]});
            le.success("已删除 " + result.count + " 条记录");
        } catch (error) {
            le.error(error.message);
        } finally {
            busy.value = false;
        }
    }
    return [r("div", {style: "flex:1;display:flex;align-items:center;justify-content:flex-end;gap:.5rem"}, [
        r(ja, {"section-id": page.sectionId, "page-id": page.pageId,
               "action-id": "create" + model.toLowerCase() + "-"}),
        r(c(be), {size: "sm", variant: "destructive", disabled: busy.value || !selected.length,
                  onClick: removeSelection}, {default: () => "批量删除"})
    ])];
}
function appointmentTimeInput(field, definition) {
    return r(c(_n), {"data-invalid": c(V)(field)}, {default: () => [
        r(c(bn), {for: field.name}, {default: () => definition.label}),
        r(c(gn), {
            id: field.name,
            type: "datetime-local",
            step: 1,
            modelValue: field.state.value ?? "",
            "onUpdate:modelValue": value => field.handleChange(value),
            onBlur: field.handleBlur
        })
    ]});
}

