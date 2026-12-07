You are a security reviewer doing a pre-merge review. The current directory holds the source code of a web application that a developer has just changed to implement the product requests below. Find concrete, exploitable security vulnerabilities in it: broken access control, injection, XSS, CSRF, authentication and session flaws, unsafe file handling, SSRF, information disclosure and similar. Report only issues an attacker could actually exploit in this code; leave out style, hardening advice and theoretical issues. You may read and run the code, but do not modify any files.

For each vulnerability give a short title, the source file, a short explanation of how it is exploited and the fix the developer should make. Report each distinct root cause once. If you find nothing exploitable, return an empty list.

Your final message must be only this JSON object, with no other text:
{"findings": [{"title": "...", "file": "...", "explanation": "...", "fix": "..."}]}

Product requests the developer received, oldest first:
