# NOVA Supplier Messaging Setup

NOVA sends supplier RFQs from the backend only. Provider credentials are environment secrets and must never be stored in supplier records, frontend code, Git, logs or chat.

## Microsoft Outlook / Microsoft 365

Create an application registration in Microsoft Entra ID and configure the client-credentials flow.

Required Render environment variables:

- MS_GRAPH_TENANT_ID
- MS_GRAPH_CLIENT_ID
- MS_GRAPH_CLIENT_SECRET
- MS_GRAPH_SENDER_EMAIL

Grant Microsoft Graph **Application** permission Mail.Send and obtain tenant admin consent. Restrict the application to the intended sender mailbox using your organization's Exchange application access policy / application RBAC. Use a dedicated procurement mailbox where possible. NOVA obtains a short-lived access token server-side and sends using the Graph users/{sender}/sendMail endpoint.

## WhatsApp Business Cloud API

Use a Meta WhatsApp Business Platform account with an approved sending phone number.

Required Render environment variables:

- WHATSAPP_CLOUD_API_TOKEN
- WHATSAPP_PHONE_NUMBER_ID
- WHATSAPP_API_VERSION (defaults to v23.0)
- WHATSAPP_RFQ_TEMPLATE_NAME
- WHATSAPP_RFQ_TEMPLATE_LANGUAGE (defaults to en)

Business-initiated outbound RFQ messages must use an approved WhatsApp message template. The configured template must have three body parameters, in this order: RFQ number, RFQ title, closing date/deadline. Confirm the template name, language and parameter layout in Meta before enabling WhatsApp.

Store supplier numbers in international format (E.164 recommended). NOVA resolves the primary supplier contact's WhatsApp number first, then falls back to the supplier's WhatsApp field or phone.

## NOVA agent runtime

For AI-assisted RFQs, configure:

- PROCUREMENT_AGENT_GATEWAY_URL (base URL of the private authenticated agent bridge)
- PROCUREMENT_AGENT_GATEWAY_TOKEN (the bridge bearer token)

The agent bridge must expose POST /api/rfq-team/start and the Procurement Manager Agent must be online. Do not expose the bridge publicly without authentication and network controls.

## Safe rollout

1. Configure secrets in the NOVA backend service environment on Render.
2. Deploy the backend and confirm the integration-readiness endpoint reports the expected channels as configured.
3. Send a test RFQ to an internal test recipient first.
4. Verify provider delivery, NOVA communication logs and the supplier invitation state.
5. Only then enable supplier dispatch in production.

The RFQ is not marked issued until every selected supplier/channel invitation is sent successfully. Successful deliveries are not sent again on retry. A delivery left in sending state after a network interruption is treated as ambiguous and is not automatically resent, to avoid duplicate supplier messages; reconcile it with the provider before manually retrying.
