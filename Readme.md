# Eddy - AI-Augmented Text Editor

Eddy is a work-in-progress AI-enhanced rich text editor (Quill; it does not edit or compile LaTeX) designed to elevate your document creation process. Inspired by tools like Overleaf, Eddy combines a sleek editing environment with powerful AI-driven features to simplify and accelerate your workflow. Whether you're drafting academic papers, reports, or other structured documents, Eddy offers robust tools for creating, organizing, and refining your content.

---

## Key Features

### 1. **Structure Templates**

- Reuse the organization of an existing document to create new work effortlessly.
- Upload a document—such as a journal article or a previous report—to generate a template for your project.

### 2. **Content Libraries**

- A Retrieval-Augmented Generation (RAG)-based context management system ensures AI interactions are grounded in factual, relevant information.
- Manage and organize factual content for seamless AI integration.

### 3. **Autocompletion**

- GitHub Copilot-style autocompletion for free text.
- Suggests contextually accurate snippets as you type, speeding up content creation.

### 4. **AI Chat Interface**

- Interact with an AI model capable of making intelligent edits to your main document.
- Review and accept or reject suggested diffs directly within the editor.
- Highlighted changes ensure clarity and easy integration of edits.

### 5. **Collaborative Work (Future Upgrade)**

- Enable real-time collaborative editing for team projects.

---

## Installation

Follow the steps below to set up Eddy on your local machine. Note that the backend currently uses textract, which does not run natively on Windows. Therefore, to run it on Windows, either find a way to install textract on Windows or run a docker image of the backend.

### Step 1: Set Up Node.js

1. Download and install **nvs** for Windows from [here](https://github.com/jasongin/nvs/releases), or for Linux follow the instructions from [here](https://github.com/jasongin/nvs).
2. For Windows: Add nvs to your system's PATH:
   - Go to **System Environment Variables** -> **Path** -> Add: `%LOCALAPPDATA%\Local\nvs`
3. Install **Node.js** using nvs:
   - Open a terminal and run: `nvs` and then select node version 23.4 or newer.
4. Install the required packages:
   - Open a terminal and run: `npm install` in the `AIEditor/frontend` folder.

### Step 2: Setup the Backend Environment

Create a new virtual environment and install the packages from the requirements.txt.
Also, the following dependencies OS are required:

**UbuntuDebian**
```bash
sudo apt-get install python3-dev libpq-dev libxml2-dev libxslt1-dev antiword unrtf poppler-utils tesseract-ocr \
flac ffmpeg lame libmad0 libsox-fmt-mp3 sox libjpeg-dev swig ghostscript pstotext
```

Next, install texlive for pandoc and then pandoc itself (2.15 or newer, for `--sandbox`):
```bash
sudo apt-get install texlive pandoc
```

> Note: For Ubuntu 24.04, there is no recompiled pstotext available. Therefore, we need to build it from source.
> Install build dependencies:
> ```bash
> sudo apt install build-essential git devscripts dpkg-dev equivs
> ```
> Clone the code from the repository:
> `https://code.launchpad.net/~git-ubuntu-import/ubuntu/+source/pstotext/+git/pstotext/+ref/ubuntu/noble`
> Switch to the directory of pstotext
> Install the dependencies listed in the debian/control file of the package:
> ```bash
> sudo mk-build-deps -i
> ```
> Install the dependency package, for me this installed no packages:
> ```bash
> sudo apt install ./pstotext-build-deps_1.9-7_all.deb
> ```
> Install the tarball and place it in the parent directory of the pstotext directory:
> http://archive.ubuntu.com/ubuntu/pool/universe/p/pstotext/pstotext_1.9.orig.tar.gz
> Remove the dependency package pstotext-build-deps_1.9-7_all.deb
> Run the build (-us skips signing the source package, -uc skips signing the .changes file):
> ```bash
> dpkg-buildpackage -us -uc
> ```
> Switch to the parent directory of the pstotext directory and make the deb executable
> ```bash
> chmod u+x pstotext_1.9-7_amd64.deb
> ```
> Install the deb package:
> ```bash
> sudo apt install ./pstotext_1.9-7_amd64.deb
> ```

**MacOS**
```bash
brew cask install xquartz
brew install poppler antiword unrtf tesseract swig
```

### Step 3: Setup the Database

Make sure that docker is installed. Choose a database password and run:
```bash
docker run --name eddy_database -p 127.0.0.1:5432:5432 -e POSTGRES_PASSWORD="$POSTGRES_PASSWORD" -d pgvector/pgvector:0.8.0-pg17
```

In the next step, we will create the right database, run this while the container is running:

```bash
docker exec -it eddy_database psql -U postgres
create database eddy_db;
\c eddy_db;
CREATE EXTENSION vector;
```

### Step 4: Configure the Backend

The backend is configured through environment variables. `backend/.env.example` lists them; the backend does not load `.env` files itself.

| Variable | Meaning |
| --- | --- |
| `EDDY_DATABASE_URL` | required, e.g. `postgresql://postgres:<password>@localhost:5432/eddy_db` |
| `EDDY_SECRET_KEY` | required, signs the login tokens; use at least 32 random characters, e.g. `openssl rand -hex 32` |
| `GEMINI_API_KEY` | Gemini API key |
| `EDDY_CORS_ORIGINS` | optional, comma separated origins of the frontend; default `http://localhost:3000,http://127.0.0.1:3000`; `*` is refused |
| `EDDY_HOST` | optional, address the development server (`python app.py`) listens on; default `127.0.0.1`. Set `0.0.0.0` to reach it from other machines or from outside a container |
| `EDDY_TRUSTED_PROXIES` | optional, number of reverse proxies in front of the server whose `X-Forwarded-For` is trusted; default `0`, the header is ignored |

#### Rate limits

| Limit | Default | Counted per | Applies to | Variable |
| --- | --- | --- | --- | --- |
| login | 10/minute | client address | `/api/login` | `EDDY_RATE_LIMIT_LOGIN` |
| register | 5/minute | client address | `/api/register` | `EDDY_RATE_LIMIT_REGISTER` |
| llm | 20/minute | user | chat, structure upload, content selection | `EDDY_RATE_LIMIT_LLM` |
| suggestions | 60/minute | user | autocompletion and title generation | `EDDY_RATE_LIMIT_SUGGESTIONS` |
| search | 60/minute | user | embedding search of documents | `EDDY_RATE_LIMIT_SEARCH` |

`EDDY_RATE_LIMIT_ENABLED=false` switches all limits off. One chat message counts once, although it can cause several model calls. Refused HTTP requests get status 429 with `Retry-After`. The counters are kept in memory: each server process counts on its own and a restart resets them. Behind a reverse proxy set `EDDY_TRUSTED_PROXIES`, otherwise all clients share the address limits.

The frontend reads `REACT_APP_DEBUG` (see `frontend/.env.example`).

## Setup from Scratch
NOTE!: This is not recommended and its only here for reference and keeping track of the initial setup.

### Step 1: Initialize the Frontend
1. Create the React app in the `AIEditor` folder by running:

```bash
npx create-react-app frontend
```

2. Install dependencies:

```bash
npm install react-quill @radix-ui/react-collapsible lucide-react --save
npm install react-router-dom --save
npm install react-confetti --save
npm install highlight.js --save
```

3. Set up TailwindCSS:

```bash
npm install -D tailwindcss
npx tailwindcss init
npm install tailwindcss-animate class-variance-authority clsx tailwind-merge lucide-react
npm install @radix-ui/react-icons
```

### Step 2: Configure TypeScript

1. Update the `tsconfig.json` file as follows:

```json
{
      "compilerOptions": {
         "baseUrl": ".",
         "paths": {
            "@/components": ["./src/components"],
            "@/components/*": ["./src/components/*"],
            "@/lib/*": ["./src/lib/*"],
            "@/*": ["./src/*"]
         }
      },
      "files": []
}
```

### Step 3: Install shadcn-ui Components

1. Initialize shadcn-ui and add components:

```bash
npx shadcn-ui@0.8.0 init
npx shadcn-ui@0.8.0 add button card menubar collapsible input label dialog alert
```

2. Update aliases in the `components.json` file to:

```json
"aliases": {
      "components": "src/components",
      "utils": "src/lib/utils"
}
```

3. Adjust imports in `.tsx` files (e.g., `button`) to use relative paths (`./...`) instead of `@/...`.



---

## Usage

### Backend

> Note: `DEBUG = True` in `backend/src/config.py` replaces the language models with mock models.

1. Activate the virtual environment.
2. Set the variables from Step 4.
3. Run the backend from `backend/src`:

```bash
cd backend/src
python app.py
```

### Administrators

Deleting a user in the admin panel removes the account, its uploaded files, chat histories and unshared documents. A document shared with others is kept: it passes to the longest standing editor, or, if nobody can edit it, to the longest standing reader.

Registration creates ordinary accounts only. Create an administrator, or promote an existing account, on the server:

```bash
cd backend/src
python create_admin.py admin@example.org
```

### Frontend

1. Select the appropriate Node.js version using nvs:

```bash
nvs
```


1. Switch to the `frontend` directory:

```bash
cd frontend
```

2. Start the frontend:

```bash
npm start
```

---

## Notes

### Development Hacks

#### Changing the Database

There are two ways to change the database:
1. They hard way: Drop the database and recreate it.
2. The soft way: Create a migration file and run it.

##### Drop the Database

Drop and then recreate the database.

CAUTION! This of course deletes all the data! Only use in development.
```bash
docker exec -it eddy_database psql -U postgres
\c postgres;
drop database eddy_db;
create database eddy_db;
\c eddy_db;
CREATE EXTENSION vector;
```

##### Create a Migration File

Since we use SQLAlchemy for database management, Alembic is used to manage database migrations. To create a new migration file, you need to have the Flask-Migrate extension installed.

Then, run the following command in `backend/src` to create a migration file. It needs the variables from Step 4:

```bash
flask --app app db migrate -m "Add new column"
```

This will create a new migration file in the `migrations` directory. You can then apply the migration by running:

```bash
flask --app app db upgrade
```

Databases created before 2026-12-22 need this once: migration `c7a1f3d9e2b4` makes uploaded files unique per user instead of globally. Back up the database first.

## Tests

The backend tests need Docker (they start and remove a `pgvector/pgvector:pg16` container), [uv](https://docs.astral.sh/uv/) and, for the upload tests, pandoc. They use neither network services nor a Gemini key. Set `EDDY_TEST_DATABASE_URL` to use a disposable database instead; its tables are dropped.

```bash
cd backend
uv run --no-project --python 3.12 --with-requirements requirements-test.txt pytest
```

Frontend:

```bash
cd frontend
npm ci
CI=true npm test -- --watchAll=false
npm run build
```

## Contribution

We welcome contributions to Eddy! If you'd like to report an issue, suggest a feature, or contribute code, feel free to submit a pull request or open an issue in the repository.

### Development Setup

- Ensure you have the required dependencies installed.
- Follow the installation instructions above to set up the development environment.
- Use consistent code formatting and adhere to project standards.

---

## Future Goals

- **Enhanced Collaboration**: Introduce real-time collaboration features for seamless teamwork.
- **Improved AI Integration**: Expand AI capabilities for even more intelligent suggestions and content organization.
- **Custom Workflows**: Enable users to define and save custom workflows for recurring tasks.

---

Thank you for using Eddy! We’re excited to help you create documents faster and smarter.