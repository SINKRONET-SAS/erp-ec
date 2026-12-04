/** @odoo-module **/
import { registry } from "@web/core/registry";
import { _t } from "@web/core/l10n/translation";
import { browser } from "@web/core/browser/browser";

// Los créditos y licencias del software quedan al alcance de cualquier usuario.
function erpecLicensesItem() {
    const url = "/erpec/licencias";
    return {
        type: "item",
        id: "erpec_licenses",
        description: _t("Licencias y créditos"),
        href: `${browser.location.origin}${url}`,
        callback: () => browser.open(url, "_blank"),
        sequence: 65,
    };
}

registry.category("user_menuitems").add("erpec_licenses", erpecLicensesItem);
