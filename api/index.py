from datetime import datetime
import os
import random
import uuid
from flask import Flask, render_template_string, request
import requests

app = Flask(__name__)

# Firebase Realtime Database (projet trading-ia-35e23)
FIREBASE_DB_URL = os.environ.get(
    "FIREBASE_DB_URL",
    "https://trading-ia-35e23-default-rtdb.europe-west1.firebasedatabase.app",
).strip()

# Variables d'environnement Vercel pour CamPay
PAYMENT_API_URL = os.environ.get("PAYMENT_API_URL", "").strip()
PAYMENT_API_KEY = os.environ.get("PAYMENT_API_KEY", "").strip()

MEMOIRE = {
    "solde_fcfa": 0.0,
    "dernier_signal": None,
    "historique_trades": [],
    "transactions": [],
}


def db_active() -> bool:
  return bool(FIREBASE_DB_URL)


def charger_etat() -> dict:
  if not db_active():
    return MEMOIRE
  try:
    url = f"{FIREBASE_DB_URL.rstrip('/')}/portefeuille.json"
    r = requests.get(url, timeout=8)
    r.raise_for_status()
    data = r.json()
    if not isinstance(data, dict):
      return MEMOIRE
    etat = {
        "solde_fcfa": float(data.get("solde_fcfa", 0.0)),
        "dernier_signal": MEMOIRE.get("dernier_signal"),
        "historique_trades": data.get("historique_trades", [])[:20],
        "transactions": data.get("transactions", [])[:20],
    }
    MEMOIRE.update(etat)
    return etat
  except Exception:
    return MEMOIRE


def sauvegarder_etat(etat: dict) -> None:
  MEMOIRE.update(etat)
  if not db_active():
    return
  try:
    url = f"{FIREBASE_DB_URL.rstrip('/')}/portefeuille.json"
    payload = {
        "solde_fcfa": float(etat.get("solde_fcfa", 0.0)),
        "historique_trades": etat.get("historique_trades", [])[:20],
        "transactions": etat.get("transactions", [])[:20],
    }
    requests.put(url, json=payload, timeout=8)
  except Exception:
    pass


def traiter_paiement_mobile(
    type_tx: str, operateur: str, montant: int, telephone: str
) -> dict:
  reference = f"TX-{uuid.uuid4().hex[:8].upper()}"

  # Mode sans API réelle : crédite/débite en FCFA pour tester et enregistrer l'opération
  if not PAYMENT_API_URL or not PAYMENT_API_KEY:
    return {
        "reference": reference,
        "confirme": True,
        "statut": f"Validé ({operateur})",
    }

  try:
    headers = {
        "Authorization": f"Token {PAYMENT_API_KEY}",
        "Content-Type": "application/json",
    }
    tel_nettoye = telephone.replace("+", "").replace(" ", "").strip()
    if len(tel_nettoye) == 9:
      tel_nettoye = f"237{tel_nettoye}"

    payload = {
        "amount": str(montant),
        "currency": "XAF",
        "from": tel_nettoye,
        "description": f"{type_tx} {operateur} - {reference}",
        "external_reference": reference,
    }
    r = requests.post(PAYMENT_API_URL, json=payload, headers=headers, timeout=15)
    data = r.json() if r.content else {}

    if r.status_code not in (200, 201, 202):
      err_msg = (
          data.get("message") or data.get("error") or f"HTTP {r.status_code}"
      )
      return {
          "reference": reference,
          "confirme": False,
          "statut": f"Erreur API : {err_msg}",
      }

    statut_api = str(data.get("status", "")).upper()
    ok = statut_api in ("SUCCESS", "SUCCESSFUL", "CONFIRMED", "PAID")
    if statut_api == "PENDING":
      statut_txt = "En attente (PENDING CamPay)"
    elif ok:
      statut_txt = "Confirmé"
    else:
      statut_txt = f"Statut : {statut_api or 'Reçu'}"

    return {
        "reference": data.get("reference") or reference,
        "confirme": ok,
        "statut": statut_txt,
    }
  except Exception as e:
    return {
        "reference": reference,
        "confirme": False,
        "statut": f"Erreur connexion API : {e}",
    }


HTML_PAGE = """
<!DOCTYPE html>
<html lang="fr">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Trading IA FCFA</title>
  <style>
    body { font-family: system-ui, -apple-system, sans-serif; background: #0f172a; color: #f8fafc; margin: 0; padding: 14px; }
    .card { max-width: 680px; margin: 0 auto 14px; background: #1e293b; border-radius: 12px; padding: 16px; box-shadow: 0 4px 16px rgba(0,0,0,0.28); }
    .solde-box { background: linear-gradient(135deg, #065f46, #047857); border: 1px solid #10b981; }
    .solde-montant { font-size: 1.9rem; font-weight: 800; margin: 4px 0 0; color: #ecfdf5; }
    .statut-db { font-size: 0.8rem; margin-top: 6px; color: #a7f3d0; }
    h2 { margin-top: 0; font-size: 1.15rem; }
    label { display: block; margin: 10px 0 6px; font-size: 0.9rem; color: #cbd5e1; }
    input, select, textarea, button { width: 100%; box-sizing: border-box; border-radius: 8px; border: 1px solid #334155; padding: 11px; font-size: 1rem; background: #0f172a; color: #f8fafc; }
    textarea { min-height: 74px; resize: vertical; }
    button { margin-top: 10px; background: #2563eb; border: none; font-weight: 700; cursor: pointer; }
    .btn-secondary { background: #334155; font-size: 0.92rem; }
    .btn-achat { background: #16a34a; }
    .btn-vente { background: #dc2626; }
    .grid-2 { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
    .badge { display: inline-block; padding: 5px 11px; border-radius: 999px; font-weight: 700; font-size: 0.85rem; margin-bottom: 8px; }
    .ACHAT, .DEPOT, .GAGNE { background: #16a34a; color: #fff; }
    .VENTE, .RETRAIT, .PERDU { background: #dc2626; color: #fff; }
    .NEUTRE { background: #ca8a04; color: #fff; }
    .meta { color: #e2e8f0; font-size: 0.95rem; line-height: 1.55; }
    .trade-box { margin-top: 14px; padding-top: 14px; border-top: 1px solid #334155; }
    .item { border-top: 1px solid #334155; padding: 10px 0; font-size: 0.88rem; line-height: 1.45; }
    .item:first-child { border-top: none; }
    .muted { color: #94a3b8; font-size: 0.82rem; }
    .alerte { background: #334155; border-left: 4px solid #38bdf8; padding: 10px 12px; border-radius: 8px; margin-bottom: 12px; font-size: 0.92rem; }
  </style>
</head>
<body>

  <div class="card solde-box">
    <div>Mon argent disponible</div>
    <div class="solde-montant">{{ "{:,.0f}".format(solde_fcfa).replace(",", " ") }} FCFA</div>
    <div class="statut-db">{{ statut_stockage }}</div>
  </div>

  {% if message_global %}
  <div class="card alerte">{{ message_global }}</div>
  {% endif %}

  <div class="card">
    <h2>Analyse IA (Signaux)</h2>
    <form method="POST" action="{{ url_for('analyser') }}">
      <label for="paire">Paire</label>
      <input id="paire" name="paire" type="text" value="{{ paire }}" required />
      <label for="prix">Prix du marché</label>
      <textarea id="prix" name="prix" required>{{ prix_brut }}</textarea>
      <button type="button" class="btn-secondary" onclick="genererNouveauxPrix()">Nouveaux prix (Variation différente)</button>
      <button type="submit">Analyser maintenant</button>
    </form>
  </div>

  {% if dernier_signal %}
  <div class="card">
    <span class="badge {{ dernier_signal.signal }}">SIGNAL IA : {{ dernier_signal.signal }} ({{ dernier_signal.confiance }}%)</span>
    <div class="meta">
      <div><strong>Paire :</strong> {{ dernier_signal.paire }} | <strong>Prix :</strong> {{ dernier_signal.dernier_prix }}</div>
      <div><strong>Avis :</strong> {{ dernier_signal.message_simple }}</div>
    </div>
    <div class="trade-box">
      <h2 style="margin-bottom:6px;">Placer ma mise maintenant (FCFA)</h2>
      <form method="POST" action="{{ url_for('miser') }}">
        <input type="hidden" name="paire" value="{{ dernier_signal.paire }}" />
        <input type="hidden" name="signal_ia" value="{{ dernier_signal.signal }}" />
        <label for="mise">Montant de la mise (FCFA)</label>
        <input id="mise" name="mise" type="number" step="100" min="100" placeholder="Ex: 1000" required />
        <div class="grid-2">
          <button type="submit" name="direction" value="ACHAT" class="btn-achat">ACHAT (Gain +85%)</button>
          <button type="submit" name="direction" value="VENTE" class="btn-vente">VENTE (Gain +85%)</button>
        </div>
      </form>
    </div>
  </div>
  {% endif %}

  {% if historique_trades %}
  <div class="card">
    <h2>Mes opérations (Gains & Pertes)</h2>
    {% for t in historique_trades %}
    <div class="item">
      <span class="badge {{ t.issue }}" style="padding:2px 8px;font-size:0.78rem;margin:0 6px 0 0;">{{ t.issue }}</span>
      <strong>{{ t.paire }}</strong> ({{ t.direction }}) — Mise : <strong>{{ t.mise_fmt }} FCFA</strong><br/>
      <span class="muted">{{ t.detail }} • {{ t.date }}</span>
    </div>
    {% endfor %}
  </div>
  {% endif %}

  <div class="card">
    <h2>Dépôt & Retrait (Orange / MTN)</h2>
    <form method="POST" action="{{ url_for('transaction') }}">
      <div class="grid-2">
        <div>
          <label for="type_tx">Action</label>
          <select id="type_tx" name="type_tx" required>
            <option value="DEPOT" selected>Dépôt</option>
            <option value="RETRAIT">Retrait</option>
          </select>
        </div>
        <div>
          <label for="operateur">Réseau</label>
          <select id="operateur" name="operateur" required>
            <option value="ORANGE">Orange Money</option>
            <option value="MTN">MTN MoMo</option>
          </select>
        </div>
      </div>
      <div class="grid-2">
        <div>
          <label for="montant">Montant (FCFA)</label>
          <input id="montant" name="montant" type="number" step="100" min="100" placeholder="Ex: 5000" required />
        </div>
        <div>
          <label for="telephone">Numéro</label>
          <input id="telephone" name="telephone" type="tel" placeholder="Ex: 6XXXXXXXX" required />
        </div>
      </div>
      <button type="submit" class="btn-achat">Valider l'opération FCFA</button>
    </form>

    {% if transactions %}
    <div style="margin-top: 14px;">
      <strong>Historique Dépôts / Retraits</strong>
      {% for tx in transactions %}
      <div class="item">
        <span class="badge {{ tx.type_tx }}" style="padding:2px 8px;font-size:0.78rem;margin:0 6px 0 0;">{{ tx.type_tx }}</span>
        <strong>{{ tx.operateur }}</strong> — <strong>{{ tx.montant_fmt }} FCFA</strong> ({{ tx.telephone }})<br/>
        <span class="muted">{{ tx.date }} • {{ tx.statut }}</span>
      </div>
      {% endfor %}
    </div>
    {% endif %}
  </div>

  <script>
    function genererNouveauxPrix() {
      const tendances = ["hausse", "baisse", "hesite"];
      const choix = tendances[Math.floor(Math.random() * tendances.length)];
      let base = +(1.10500 + Math.random() * 0.00500).toFixed(5);
      let serie = [base];
      for (let i = 1; i < 8; i++) {
        let pas = (Math.random() * 0.00018);
        if (choix === "hausse") base += (i < 3 ? -pas * 0.3 : pas);
        else if (choix === "baisse") base -= (i < 3 ? -pas * 0.3 : pas);
        else base += (Math.random() > 0.5 ? pas : -pas);
        serie.push(+base.toFixed(5));
      }
      document.getElementById("prix").value = serie.join(", ");
    }
  </script>
</body>
</html>
"""


def moyenne(valeurs: list[float]) -> float:
  return sum(valeurs) / len(valeurs) if valeurs else 0.0


def analyser_ia_simple(paire: str, prix_brut: str) -> dict:
  nettoye = prix_brut.replace(",", " ").replace(";", " ").split()
  valeurs = [float(x) for x in nettoye]
  if len(valeurs) < 4:
    raise ValueError("Entre au moins 4 prix.")

  moy_avant = moyenne(valeurs[:-2])
  moy_recente = moyenne(valeurs[-3:])
  dernier = valeurs[-1]
  precedent = valeurs[-2]

  if moy_recente > moy_avant and dernier >= precedent:
    signal, confiance = "ACHAT", random.randint(68, 82)
    msg = "Le prix monte nettement : l'IA suggère un ACHAT."
  elif moy_recente < moy_avant and dernier <= precedent:
    signal, confiance = "VENTE", random.randint(68, 82)
    msg = "Le prix descend nettement : l'IA suggère une VENTE."
  else:
    signal, confiance = "NEUTRE", 50
    msg = "Le marché hésite : mieux vaut attendre ou miser petit."

  return {
      "paire": paire.strip() or "EUR/USD OTC",
      "signal": signal,
      "confiance": confiance,
      "dernier_prix": f"{dernier:.5f}",
      "message_simple": msg,
  }


def rendre_page(etat: dict, message_global=None, paire="EUR/USD OTC", prix_brut=""):
  statut_stockage = (
      "Firebase connecté • Mode paiement : API réelle"
      if (db_active() and PAYMENT_API_URL and PAYMENT_API_KEY)
      else (
          "Firebase connecté • Mode dépôt/retrait : test/enregistrement"
          if db_active()
          else "Mode local"
      )
  )
  return render_template_string(
      HTML_PAGE,
      solde_fcfa=etat.get("solde_fcfa", 0.0),
      statut_stockage=statut_stockage,
      paire=paire,
      prix_brut=prix_brut,
      dernier_signal=etat.get("dernier_signal"),
      historique_trades=etat.get("historique_trades", []),
      transactions=etat.get("transactions", []),
      message_global=message_global,
  )


@app.route("/", methods=["GET"])
def index():
  return rendre_page(charger_etat())


@app.route("/analyser", methods=["POST"])
def analyser():
  etat = charger_etat()
  paire = request.form.get("paire", "EUR/USD OTC")
  prix_brut = request.form.get("prix", "")
  msg = None
  try:
    etat["dernier_signal"] = analyser_ia_simple(paire, prix_brut)
    sauvegarder_etat(etat)
  except Exception as e:
    msg = f"Erreur d'analyse : {e}"
  return rendre_page(etat, message_global=msg, paire=paire, prix_brut=prix_brut)


@app.route("/miser", methods=["POST"])
def miser():
  etat = charger_etat()
  paire = request.form.get("paire", "EUR/USD OTC")
  signal_ia = request.form.get("signal_ia", "NEUTRE")
  direction = request.form.get("direction", "ACHAT")
  mise_str = request.form.get("mise", "0")
  try:
    mise = float(mise_str)
    if mise <= 0:
      raise ValueError("La mise doit être supérieure à 0 FCFA.")
    if mise > etat["solde_fcfa"]:
      return rendre_page(
          etat, message_global="Solde FCFA insuffisant !", paire=paire
      )

    proba_gain = (
        0.62
        if (signal_ia == direction and signal_ia in ("ACHAT", "VENTE"))
        else (0.48 if signal_ia == "NEUTRE" else 0.38)
    )
    gagne = random.random() < proba_gain
    if gagne:
      gain_net = round(mise * 0.85)
      etat["solde_fcfa"] += gain_net
      issue, detail = "GAGNE", f"Gain net : +{gain_net:,} FCFA".replace(",", " ")
      msg = f"Bravo ! Trade gagné (+{gain_net:,} FCFA).".replace(",", " ")
    else:
      etat["solde_fcfa"] -= mise
      issue, detail = "PERDU", f"Perte : -{int(mise):,} FCFA".replace(",", " ")
      msg = f"Trade perdu (-{int(mise):,} FCFA).".replace(",", " ")

    etat["historique_trades"].insert(
        0,
        {
            "paire": paire,
            "direction": direction,
            "mise_fmt": f"{int(mise):,}".replace(",", " "),
            "issue": issue,
            "detail": detail,
            "date": datetime.now().strftime("%H:%M:%S"),
        },
    )
    del etat["historique_trades"][20:]
    sauvegarder_etat(etat)
    return rendre_page(etat, message_global=msg, paire=paire)
  except Exception as e:
    return rendre_page(etat, message_global=f"Erreur : {e}", paire=paire)


@app.route("/transaction", methods=["POST"])
def transaction():
  etat = charger_etat()
  type_tx = request.form.get("type_tx", "DEPOT")
  operateur = request.form.get("operateur", "ORANGE")
  montant_str = request.form.get("montant", "0")
  telephone = request.form.get("telephone", "").strip()
  try:
    montant = int(float(montant_str))
    if montant <= 0:
      raise ValueError("Montant invalide.")
    if type_tx == "RETRAIT" and montant > etat["solde_fcfa"]:
      return rendre_page(
          etat, message_global="Solde insuffisant pour ce retrait."
      )

    res = traiter_paiement_mobile(type_tx, operateur, montant, telephone)
    if res["confirme"]:
      if type_tx == "DEPOT":
        etat["solde_fcfa"] += montant
        msg = f"Dépôt de {montant:,} FCFA validé ({operateur}).".replace(
            ",", " "
        )
      else:
        etat["solde_fcfa"] -= montant
        msg = f"Retrait de {montant:,} FCFA validé ({operateur}).".replace(
            ",", " "
        )
    else:
      msg = f"Opération {res['reference']} : {res['statut']}."

    etat["transactions"].insert(
        0,
        {
            "type_tx": type_tx,
            "operateur": operateur,
            "montant_fmt": f"{montant:,}".replace(",", " "),
            "telephone": telephone,
            "date": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "statut": f"{res['statut']} • {res['reference']}",
        },
    )
    del etat["transactions"][20:]
    sauvegarder_etat(etat)
    return rendre_page(etat, message_global=msg)
  except Exception as e:
    return rendre_page(etat, message_global=f"Erreur : {e}")


if __name__ == "__main__":
  app.run(host="127.0.0.1", port=5000, debug=False)
