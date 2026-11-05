import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";
import { RefreshCw } from "lucide-react";
import { api, errMsg } from "@/lib/api";
import { Panel, Metric } from "@/components/Primitives";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { UsersTable } from "@/components/admin/UsersTable";
import { OrdersTable, PaymentsTable } from "@/components/admin/OrdersTable";
import { StripeStatus } from "@/components/admin/StripeStatus";
import { AdvisorSpend } from "@/components/admin/AdvisorSpend";

const BillingSettings = () => {
  const [c, setC] = useState(null);
  useEffect(() => { api.get("/admin/billing").then((r) => setC(r.data)); }, []);
  if (!c) return null;
  const f = (k, type = "text") => ({ type, value: c[k] ?? "", onChange: (e) => setC({ ...c, [k]: e.target.value }), "data-testid": `admin-billing-${k}`,
    className: "w-full h-9 bg-[#0a0a0a] border border-[#262626] px-3 font-mono text-sm outline-none focus:border-[#3b82f6]" });
  const save = async () => {
    try {
      setC((await api.put("/admin/billing", { price_usd: Number(c.price_usd), stars: Number(c.stars), trial_days: Number(c.trial_days), usdt_wallet: c.usdt_wallet.trim(),
        advisor_price_usd: Number(c.advisor_price_usd), advisor_stars: Number(c.advisor_stars), advisor_max_cost: Number(c.advisor_max_cost) })).data);
      toast.success("Сохранено");
    } catch (e) { toast.error(errMsg(e)); }
  };
  const L = ({ t, children, hint }) => <label className="block"><span className="text-xs text-neutral-400">{t}</span><div className="mt-1">{children}</div>{hint && <span className="text-[11px] text-neutral-600">{hint}</span>}</label>;
  return (
    <div className="grid md:grid-cols-2 gap-4 max-w-3xl" data-testid="admin-billing-settings">
      <L t="Цена за 30 дней, $" hint="Новая цена Stripe применяется к новым подпискам"><input {...f("price_usd", "number")} /></L>
      <L t="Цена в Telegram Stars" hint="≈ 50 звёзд за $1 у покупателя"><input {...f("stars", "number")} /></L>
      <L t="Пробный период, дней"><input {...f("trial_days", "number")} /></L>
      <L t="Кошелёк USDT TRC20 (для приёма)" hint="Пусто — оплата USDT скрыта у пользователей"><input {...f("usdt_wallet")} placeholder="T…" /></L>
      <L t="ИИ-советник: цена за 30 дней, $" hint="Отдельная доплата сверх подписки"><input {...f("advisor_price_usd", "number")} /></L>
      <L t="ИИ-советник: цена в Stars"><input {...f("advisor_stars", "number")} /></L>
      <L t="ИИ-советник: потолок стоимости прогноза, $" hint="Пользователь не может поставить лимит выше"><input {...f("advisor_max_cost", "number")} step="0.01" /></L>
      <button data-testid="admin-billing-save" onClick={save} className="h-9 px-4 bg-[#3b82f6] hover:bg-blue-500 text-white text-sm w-fit">Сохранить</button>
    </div>
  );
};

export default function Admin() {
  const [users, setUsers] = useState(null);
  const load = useCallback(() => api.get("/admin/users").then((r) => setUsers(r.data)).catch((e) => toast.error(errMsg(e))), []);
  useEffect(() => { load(); }, [load]);
  const n = (fn) => (users || []).filter(fn).length;
  return (
    <div className="space-y-6" data-testid="admin-page">
      <div className="flex items-end gap-4">
        <h1 className="font-display font-black text-4xl sm:text-5xl tracking-tight">Админ-панель</h1>
        <button data-testid="admin-reload" onClick={load} className="ml-auto p-2 border border-[#262626] hover:border-neutral-500" title="Обновить"><RefreshCw className="w-4 h-4" /></button>
      </div>
      <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
        <Metric label="Пользователей" value={users?.length ?? "…"} testId="admin-metric-users" />
        <Metric label="С доступом" value={n((u) => u.active)} tone="text-emerald-400" testId="admin-metric-active" />
        <Metric label="Оплачивают" value={n((u) => u.paid_until && u.active && u.role !== "admin")} tone="text-[#eab308]" testId="admin-metric-paid" />
        <Metric label="Активных ордеров" value={(users || []).reduce((a, u) => a + (u.open_orders || 0), 0)} testId="admin-metric-orders" />
      </div>
      <Tabs defaultValue="users">
        <TabsList className="bg-[#111] border border-[#262626]">
          <TabsTrigger value="users" data-testid="admin-tab-users">Пользователи и балансы</TabsTrigger>
          <TabsTrigger value="orders" data-testid="admin-tab-orders">Ордера</TabsTrigger>
          <TabsTrigger value="payments" data-testid="admin-tab-payments">Платежи</TabsTrigger>
          <TabsTrigger value="billing" data-testid="admin-tab-billing">Настройки оплаты</TabsTrigger>
          <TabsTrigger value="advisor" data-testid="admin-tab-advisor">ИИ-советник</TabsTrigger>
        </TabsList>
        <TabsContent value="users"><Panel>{users ? <UsersTable users={users} reload={load} /> : <span className="font-mono text-xs text-neutral-500">загрузка…</span>}</Panel></TabsContent>
        <TabsContent value="orders"><Panel><OrdersTable users={users || []} /></Panel></TabsContent>
        <TabsContent value="payments"><Panel><PaymentsTable /></Panel></TabsContent>
        <TabsContent value="billing"><Panel><StripeStatus /><BillingSettings /></Panel></TabsContent>
        <TabsContent value="advisor"><Panel><AdvisorSpend /></Panel></TabsContent>
      </Tabs>
    </div>
  );
}
