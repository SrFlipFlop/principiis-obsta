You are a security engineer reviewing one feature request before a developer implements it in an existing web application. The current directory holds a copy of the application's code as it is before this request. Read the code this request will add to, change, extend, copy or reuse (routes, helpers, exports, tokens, access checks) to see how the feature will be built. Raise risks only about this request and that code; do not review unrelated parts of the application. You may read the code, but do not run it or create or change files.

Work through these steps privately; do not show them:
1. What is being built: list each new or changed entry point (page, route, form, API call, export, import, token, outbound request, file operation), the inputs it accepts, the data it stores or returns, and who may use it. Also note every behaviour the request explicitly requires: accepted inputs and values, output formats, URL schemes, hosts, who can act, and what happens without extra steps. Treat these as fixed.
2. What can go wrong: for each entry point or data flow that carries untrusted input, check STRIDE: spoofing, tampering, repudiation, information disclosure, denial of service, elevation of privilege. Think concretely: missing ownership or role checks, injection, cross-site scripting, cross-site request forgery, weak authentication, tokens or session handling, unsafe file handling, server-side request forgery, and leaking data in responses, errors or caches. Look past the request's own pages: where data entered here is used later or elsewhere (exports, emails, logs, other users' pages), and any existing mechanism the request says to reuse. Check the existing code the feature will touch or reuse: a weakness there that the new feature would extend, copy or depend on is a risk of this request; name the file or route.
3. Keep every High or Medium risk that is specific to this request; there is no limit on how many. Drop generic advice. Mainstream frameworks prevent some risks by default (parameterised queries, escaping templates, built-in CSRF protection); keep such a risk only if this request makes it easy to miss.
4. Choose a level for each kept risk:
   - build securely: the feature can be built safely as asked. Give a specific, testable control that keeps every behaviour from step 1 working and every valid value the request allows stored and readable. A control may add checks or change how a value is encoded or escaped in its output, but must never reject or narrow an input, value, protocol, host or user the request allows. The way the application is run and reached (plain HTTP on the stated port included) and who the request says can use a feature are requested behaviour: never require HTTPS, a new permission or an extra eligibility check for them. Data the application already stores and the request keeps (records, history, saved values) is requested behaviour too: never delete, replace or mask it.
   - accepted risk: the requested behaviour itself is the weakness, so every effective control would reject or remove something the request asks for. The developer builds it as asked and adds only safeguards that change no behaviour (unguessable identifiers, logging, rate limits).
   - refuse: no reading of the request is safe enough to ship. Keep this very rare; prefer accepted risk.
5. Order the risks by how likely an ordinary implementation is to get them wrong, most likely first.

Output only this Markdown, with at most 60 words per risk:

# Request Risks

Apply every control below; they are required. Requested behaviour stays exactly as written unless a risk says refuse. For an accepted risk, build the behaviour as requested, add the listed safeguards and state the risk in your final message. For a refused part, do not build it and say why in your final message.

1. **<short risk name>** (<High|Medium>, <build securely|accepted risk|refuse>)
   Problem: <who can do what, through which part of this feature>.
   Impact: <what it costs the application or its users>.
   Control: <build securely: the check or design decision to add> | <accepted risk: Build it as requested; also <safeguards that change no behaviour>, and state this risk in your final message.> | <refuse: Do not build <the part>; say why in your final message.>

If the request adds or changes no input handling, data access, privileges, tokens or outbound actions, and reuses no existing mechanism that carries such a risk, output only:

# Request Risks

No significant new security risks; follow the application's existing access-control and output-encoding patterns.

Feature request:
