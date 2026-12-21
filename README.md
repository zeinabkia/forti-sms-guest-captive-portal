# Guest WiFi Captive Portal

A mobile-number-based guest WiFi registration and authentication system integrated with FortiGate, FreeRADIUS, and an internal SMS gateway.

## 1. Overview

This project provides an automated guest WiFi onboarding process.

Guests connect to the organization's Guest SSID and are redirected to a captive portal. They enter their mobile number, receive temporary WiFi credentials via SMS, and use those credentials to authenticate.

Authentication is handled by FreeRADIUS, while FortiGate controls network access.

The configured session duration is 8 hours.

## 2. Architecture

```text
Guest Device
     |
     v
Guest WiFi SSID
     |
     v
FortiGate Firewall
     |
     | Captive Portal Redirect
     v
FastAPI Guest Portal
     |
     +------> PostgreSQL
     |
     +------> Jarchi SMS API
     |
     v
Guest receives username and password
     |
     v
FortiGate RADIUS Authentication
     |
     v
FreeRADIUS
     |
     v
PostgreSQL
     |
     v
Guest Network Access
```

## 3. Technology Stack

| Component | Technology |
|---|---|
| Application Backend | Python / FastAPI |
| Application Server | Uvicorn |
| Database | PostgreSQL 16 |
| Authentication | FreeRADIUS |
| Container Platform | Docker / Docker Compose |
| Firewall Integration | FortiGate |
| SMS Gateway | Jarchi Internal API |

## 4. Project Structure

```text
guest-portal/
├── app/
│   ├── main.py
│   ├── sms.py
│   ├── static/
│   │   └── style.css
│   └── templates/
│       ├── fortigate_auth.html
│       ├── login.html
│       └── register.html
├── radius/
│   ├── Dockerfile
│   ├── entrypoint.sh
│   ├── clients-fw-lan.conf.example
│   └── sites-enabled/
│       └── default
├── .dockerignore
├── .gitignore
├── Dockerfile
├── docker-compose.yml
├── requirements.txt
└── README.md
```

The actual RADIUS client configuration is intentionally excluded from Git because it contains a shared secret.

## 5. Main Components

### FastAPI Application

Responsible for:
- Serving the captive portal pages.
- Handling guest registration.
- Generating temporary usernames and passwords.
- Managing portal sessions.
- Sending credentials to the SMS gateway.
- Processing FortiGate authentication callbacks.
- Communicating with PostgreSQL.

### PostgreSQL

Stores application data, guest accounts, authentication information, and related records.

### FreeRADIUS

Provides centralized RADIUS authentication for guest WiFi users.

It validates guest credentials against the configured PostgreSQL database and applies the configured session attributes.

### Jarchi SMS Integration

The application communicates with the internal Jarchi notification API to send guest credentials.

SMS credentials must be provided through environment variables.

## 6. Environment Configuration

Create a local `.env` file before deployment.

The configuration includes the environment variables referenced by Docker Compose and the application, such as:

- `POSTGRES_PASSWORD`
- `RADIUS_DB_PASSWORD`
- `RADIUS_FW_LAN_SECRET`
- `JARCHI_API_URL`
- `JARCHI_CLIENT_UUID`
- `JARCHI_CLIENT_SECRET`
- `JARCHI_TEMPLATE`

Use the actual variable names defined in the deployment configuration.

Never commit `.env` or real credentials to Git.

## 7. FreeRADIUS Client Configuration

The repository includes:

`radius/clients-fw-lan.conf.example`

Before building the RADIUS image, create the local configuration file:

```bash
cp radius/clients-fw-lan.conf.example radius/clients-fw-lan.conf
```

Configure the appropriate FortiGate client address and RADIUS shared secret.

The real configuration file must remain excluded from Git.

## 8. Deployment

Requirements:
- Linux server
- Docker Engine
- Docker Compose
- Network connectivity to FortiGate
- Network connectivity to the Jarchi SMS API

After configuring the environment and local RADIUS client file, start the services using Docker Compose:

```bash
docker compose up -d --build
```

Check service status:

```bash
docker compose ps
```

View service logs:

```bash
docker compose logs -f
```

## 9. Health Checks

The application provides the following health endpoints:

| Endpoint | Purpose |
|---|---|
| `/healthz` | Application health |
| `/health/db` | Database connectivity |

Example:

```bash
curl http://127.0.0.1:8000/healthz
curl http://127.0.0.1:8000/health/db
```

## 10. FortiGate Integration

FortiGate is responsible for:
- Managing the Guest VLAN and SSID traffic.
- Redirecting unauthenticated guests to the captive portal.
- Communicating with the RADIUS server for authentication.
- Enforcing guest access policies.

The portal URL and RADIUS server address must match the actual deployment environment.

Example portal URL:

```text
http://172.17.19.21:8000/fortigate/portal
```

Configure the RADIUS server address, authentication port, and shared secret consistently on FortiGate and FreeRADIUS.

Default RADIUS ports:
- Authentication: UDP 1812
- Accounting: UDP 1813

## 11. Security Considerations

- Never commit `.env` files.
- Never commit real RADIUS client configurations or shared secrets.
- Use strong, unique secrets for database and RADIUS communication.
- Restrict access to the application and database ports.
- Use private repository access.
- Do not expose PostgreSQL or RADIUS services to untrusted networks.
- Review firewall policies before deployment.

## 12. Session Management

The configured RADIUS session timeout is 28,800 seconds (8 hours).

Application-side account expiration is also checked during authentication.

## 13. Repository

This project should be maintained in a private Git repository.

Deployment-specific configuration and credentials must be managed separately from the source code.
