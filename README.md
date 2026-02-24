# 🛡️ Transparent Aid Tracker  
### Blockchain-Simulated Humanitarian Aid Distribution & Verification System

---

## 🌍 Overview

Transparent Aid Tracker is a full-stack web application built using Flask and SQLite that simulates blockchain principles to ensure transparency, accountability, and tamper detection in humanitarian aid distribution.

The system tracks aid batches from creation to beneficiary confirmation using:

- 🔗 SHA-256 hash-linked transaction blocks  
- 📦 QR-based batch tracking  
- 👥 Role-based access control  
- 📜 Public ledger transparency  
- 🔍 Blockchain integrity verification  
- 🔒 Aadhaar privacy protection via hashing  

This project demonstrates how blockchain-inspired architectures can improve trust and traceability in humanitarian supply chains.

---

## 🎯 Problem Statement

Humanitarian aid systems often face:

- Lack of transparency  
- Unauthorized redistribution  
- Data tampering  
- Quantity discrepancies  
- Weak beneficiary verification  

Transparent Aid Tracker addresses these issues through a hash-linked ledger model and structured verification workflow.

---

## 🏗️ System Architecture

### 🖥 Backend
- Python
- Flask Framework
- SQLite Database

### 🎨 Frontend
- HTML (Jinja Templates)
- Custom CSS UI
- JavaScript (QR Scanner + Geolocation)

### 🔐 Security
- SHA-256 hashing
- Blockchain-style linked transactions
- Aadhaar hashing (raw values never stored)
- Role-based session control

### 📷 QR Integration
- QR code generation using Python `qrcode`
- Camera-based scanning using `html5-qrcode`
- QR image upload support
- Manual ID fallback

---

## 🔐 Roles & Permissions

| Role | Capabilities |
|------|--------------|
| 🔑 Admin | Full system access |
| 🎁 Donor | Create aid batches, view dashboard & ledger |
| 🚚 Distributor | Scan QR codes, record deliveries |

Session-based authentication ensures secure access control.

---

## 🔄 System Workflow

### 1️⃣ Aid Batch Creation
- Generates unique sequential Aid IDs (e.g., AID-1001)
- Creates genesis blockchain transaction
- Stores batch details in database
- Generates QR code for tracking

---

### 2️⃣ Aid Distribution
- QR scan via camera
- Manual Aid ID entry
- QR image upload option
- GPS location capture
- Partial quantity distribution allowed
- Automatic remaining stock validation
- Prevents over-distribution

Each delivery generates a new blockchain-linked transaction block.

---

### 3️⃣ Beneficiary Confirmation
- Beneficiary confirms receipt
- Aadhaar number hashed using SHA-256
- Raw Aadhaar never stored
- Records actual quantity received
- System assigns status:
  - VERIFIED
  - PENDING
  - DISCREPANCY

---

### 4️⃣ Blockchain Verification

The system recalculates every stored hash and compares it with computed values.

If:
- All hashes match → Blockchain Valid  
- Any mismatch → Tampering Detected  

---

## ⛓ Blockchain Implementation Logic

Each transaction block stores:

- `previous_hash`
- `current_hash`
- `timestamp`
- `aid_id`
- `action`
- `quantity`
- `location`
- `verification_status`

Hash formula:

```python
SHA-256(previous_hash + aid_id + transaction_data + timestamp)
```

If any record is modified, the chain breaks and verification fails.

---

## 📊 Dashboard Features

Displays:

- Total batches
- Total deliveries
- Verified deliveries
- Pending confirmations
- Discrepancies
- Per-batch verification summary

Provides real-time transparency overview.

---

## 📜 Public Ledger

Three-column structure:

- 📦 Created Blocks
- 🚚 Delivered Blocks
- ✅ Confirmed Receipts

Each block shows:

- Hash preview
- Timestamp
- Quantity
- Location
- Verification status

Designed to simulate a blockchain explorer.

---

## 🗄️ Database Schema

### `aid_batches`
- id
- aid_id
- donor_name
- aid_type
- quantity
- created_timestamp

### `aid_transactions`
- id
- aid_id
- action
- volunteer_name
- location
- latitude
- longitude
- quantity
- timestamp
- previous_hash
- hash
- verification_status
- beneficiary_name
- aadhaar_hash
- quantity_received
- delivery_tx_id

---

## 🛠 Installation & Setup

### 1️⃣ Clone Repository

```bash
git clone <repository-url>
cd transparent-aid-tracker
```

### 2️⃣ Create Virtual Environment

```bash
python -m venv venv
```

Activate:

Windows:
```bash
venv\Scripts\activate
```

Mac/Linux:
```bash
source venv/bin/activate
```

### 3️⃣ Install Dependencies

```bash
pip install flask qrcode pillow
```

### 4️⃣ Run Application

```bash
python app.py
```

Open browser:

```
http://127.0.0.1:5000
```

---

## 📁 Project Structure

```
├── app.py
├── database.db
├── static/
│   ├── style.css
│   └── qr/
├── templates/
│   ├── base.html
│   ├── login.html
│   ├── dashboard.html
│   ├── create.html
│   ├── distribute.html
│   ├── distributor.html
│   ├── ledger.html
│   ├── verify.html
│   └── beneficiary_confirm.html
└── README.md
```

---

## 🔒 Security & Integrity Features

- SHA-256 transaction hashing
- Aadhaar privacy via hashing
- Hash-linked ledger structure
- Over-distribution prevention
- Role-based route restriction
- Tamper detection engine
- GPS logging for deliveries

---

## 🚀 Future Enhancements

- Real blockchain integration (Ethereum / Hyperledger)
- Role-based password authentication
- Cloud deployment
- REST API endpoints
- Advanced analytics dashboard
- Multi-organization support

---

## 🎓 Academic Value

This project demonstrates:

- Blockchain principles (hash chaining)
- Cryptographic integrity verification
- Secure database design
- Role-based access control
- Data privacy implementation
- Full-stack web development

This project is developed for educational and demonstration purposes.
