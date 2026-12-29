import type { Schemas } from "@hsp/api-client";
import { fieldErrors, result } from "@hsp/domain";
import { Button, Dialog, Failure, Field, Loading } from "@hsp/ui-web";
import { useInfiniteQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate, useSearch } from "@tanstack/react-router";
import { type FormEvent, useDeferredValue, useState } from "react";

import { type Node, type Unit, useApi, useMay, useSocietyId } from "../app/api";
import { m } from "../i18n";
import { AddFlats } from "./add-flats";
import { Facade } from "./facade";
import { asTree, placeOf, useNodes, useRegister, useUnits } from "./queries";

type Open = "node" | "edit" | "remove" | "flats" | null;

export function BuildingsPage() {
  const nodes = useNodes();
  const mayManage = useMay("society.structure.manage");
  const search = useSearch({ strict: false }) as { node?: string };
  const [open, setOpen] = useState<Open>(null);
  const [text, setText] = useState("");
  if (nodes.isPending) return <Loading />;
  if (nodes.isError) return <Failure error={nodes.error} retry={() => void nodes.refetch()} />;
  const tree = asTree(nodes.data);
  const chosen = tree.find(({ node }) => node.id === search.node) ?? tree.find(({ units }) => units > 0) ?? tree[0];
  const close = () => setOpen(null);
  return (
    <>
      <div className="page-head">
        <h1>{m.buildings.title}</h1>
        {mayManage && (
          <Button look={tree.length ? "plain" : "main"} onClick={() => setOpen("node")}>
            {m.buildings.addNode}
          </Button>
        )}
      </div>
      {tree.length === 0 && (
        <div className="empty">
          <h2>{m.buildings.empty}</h2>
          <p>{m.buildings.emptyHelp}</p>
        </div>
      )}
      {chosen && (
        <div className="site">
          <div>
            <input
              type="search"
              aria-label={m.buildings.search}
              placeholder={m.buildings.search}
              value={text}
              onChange={(event) => setText(event.target.value)}
            />
            <Tree tree={tree} chosen={chosen.node.id} pick={() => setText("")} />
          </div>
          {text.trim() ? (
            <Found text={text.trim()} nodes={nodes.data} />
          ) : (
            <section aria-label={chosen.node.name}>
              <div className="page-head">
                <div>
                  <h2>{chosen.node.name}</h2>
                  <p className="quiet">
                    {m.nodeKind[chosen.node.kind]}, {m.buildings.count(chosen.units)}
                  </p>
                </div>
                {mayManage && (
                  <div className="actions">
                    <Button look="main" onClick={() => setOpen("flats")}>
                      {m.addFlats.open}
                    </Button>
                    <Button onClick={() => setOpen("edit")}>{m.buildings.editNode}</Button>
                    {chosen.units === 0 && !nodes.data.some((node) => node.parent_id === chosen.node.id) && (
                      <Button look="danger" onClick={() => setOpen("remove")}>
                        {m.buildings.removeNode}
                      </Button>
                    )}
                  </div>
                )}
              </div>
              <Building key={chosen.node.id} node={chosen.node} nodes={nodes.data} />
            </section>
          )}
        </div>
      )}
      {open === "node" && <NodeDialog nodes={nodes.data} close={close} />}
      {open === "edit" && chosen && <NodeDialog nodes={nodes.data} node={chosen.node} close={close} />}
      {open === "remove" && chosen && <RemoveDialog node={chosen.node} close={close} />}
      {open === "flats" && chosen && <AddFlats node={chosen.node} close={close} />}
    </>
  );
}

function Tree(props: { tree: ReturnType<typeof asTree>; chosen: string; pick: () => void }) {
  const societyId = useSocietyId();
  return (
    <ul className="tree" aria-label={m.buildings.list}>
      {props.tree.map(({ node, depth, units }) => (
        <li key={node.id} style={{ paddingLeft: depth * 18 }}>
          <Link
            to="/s/$societyId/buildings"
            params={{ societyId }}
            search={{ node: node.id }}
            className={node.id === props.chosen ? "chosen" : ""}
            aria-current={node.id === props.chosen ? "true" : undefined}
            onClick={props.pick}
          >
            <span>{node.name}</span>
            <span className="quiet">{units}</span>
          </Link>
        </li>
      ))}
    </ul>
  );
}

function Building({ node, nodes }: { node: Node; nodes: Node[] }) {
  const units = useUnits(node.id);
  const register = useRegister(node.id).data;
  if (units.isPending) return <Loading />;
  if (units.isError) return <Failure error={units.error} retry={() => void units.refetch()} />;
  if (units.data.length === 0)
    return (
      <div className="empty">
        <h2>{m.buildings.noFlats}</h2>
        <p>{m.buildings.noFlatsHelp}</p>
      </div>
    );
  // Wings are drawn side by side, each with its own floors.
  const parts = [...Map.groupBy(units.data, (unit) => unit.node_id)];
  return (
    <>
      {register && <Legend kinds={[...register.values()].map((row) => row.lived_in_by)} />}
      <div className="street">
      {parts.map(([part, flats]) => (
        <div key={part ?? ""}>
          {parts.length > 1 && <h3>{nodes.find((other) => other.id === part)?.name ?? m.buildings.whole}</h3>}
          <Facade
            units={flats}
            {...(register && {
              look: (unit: Unit) => {
                const kind = register.get(unit.id)?.lived_in_by ?? "empty";
                return { name: kind, label: m.lived[kind] };
              },
            })}
          />
        </div>
      ))}
      </div>
    </>
  );
}

/** What the colours of the windows mean, with how many there are. */
function Legend({ kinds }: { kinds: (Schemas["OccupancyKind"] | null)[] }) {
  return (
    <ul className="legend" aria-label={m.lived.label}>
      {(["owner", "let", "company", "caretaker", "empty"] as const).map((kind) => {
        const count = kinds.filter((one) => (one ?? "empty") === kind).length;
        return (
          count > 0 && (
            <li key={kind}>
              <span className={`window ${kind}`} aria-hidden="true" />
              {m.lived[kind]} <strong>{count}</strong>
            </li>
          )
        );
      })}
    </ul>
  );
}

function Found({ text, nodes }: { text: string; nodes: Node[] }) {
  const api = useApi();
  const society_id = useSocietyId();
  const q = useDeferredValue(text);
  const query = useInfiniteQuery({
    queryKey: [society_id, "structure", "search", q],
    initialPageParam: undefined as string | undefined,
    queryFn: ({ pageParam }) =>
      result(
        api.GET("/api/v1/societies/{society_id}/units", {
          params: { path: { society_id }, query: { q, ...(pageParam ? { cursor: pageParam } : {}) } },
        }),
      ),
    getNextPageParam: (page) => page.next_cursor ?? undefined,
  });
  if (query.isPending) return <Loading />;
  if (query.isError) return <Failure error={query.error} />;
  const units = query.data.pages.flatMap((page) => page.items);
  return (
    <section>
      {!query.hasNextPage && <p role="status">{m.buildings.found(units.length)}</p>}
      <ul className="choices">
        {units.map((unit) => (
          <li key={unit.id}>
            <Link to="/s/$societyId/flats/$unitId" params={{ societyId: society_id, unitId: unit.id }}>
              <strong>{unit.label}</strong>
              <span className="quiet">{placeOf(nodes, unit.node_id) || m.buildings.whole}</span>
            </Link>
          </li>
        ))}
      </ul>
      {query.hasNextPage && (
        <Button busy={query.isFetchingNextPage} onClick={() => void query.fetchNextPage()}>
          {m.common.more}
        </Button>
      )}
    </section>
  );
}

const LEVEL = { phase: 0, tower: 1, building: 1, wing: 2 } as const;

function NodeDialog({ nodes, node, close }: { nodes: Node[]; node?: Node; close: () => void }) {
  const api = useApi();
  const society_id = useSocietyId();
  const queries = useQueryClient();
  const navigate = useNavigate();
  const [kind, setKind] = useState<Node["kind"]>(node?.kind ?? "tower");
  const save = useMutation({
    mutationFn: (values: FormData) => {
      const body = {
        name: String(values.get("name")),
        parent_id: String(values.get("parent")) || null,
        has_lift: values.get("lift") === "on",
      };
      return result<Schemas["NodeView"]>(
        node
          ? api.PUT("/api/v1/societies/{society_id}/structure-nodes/{node_id}", {
              params: { path: { society_id, node_id: node.id } },
              body: { ...body, version: node.version },
            })
          : api.POST("/api/v1/societies/{society_id}/structure-nodes", {
              params: { path: { society_id } },
              body: { ...body, kind },
            }),
      );
    },
    onSuccess: async (saved) => {
      await queries.invalidateQueries({ queryKey: [society_id, "structure"] });
      await navigate({ to: "/s/$societyId/buildings", params: { societyId: society_id }, search: { node: saved.id } });
      close();
    },
  });
  const errors = fieldErrors(save.error);
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    save.mutate(new FormData(event.currentTarget));
  }
  const parents = asTree(nodes).filter(({ node: other }) => LEVEL[other.kind] < LEVEL[kind]);
  return (
    <Dialog title={node ? m.buildings.editNode : m.buildings.addNode} close={close}>
      <form onSubmit={submit}>
        {save.isError && <Failure error={save.error} />}
        {!node && (
          <Field label={m.buildings.kind}>
            {(field) => (
              <select {...field} value={kind} onChange={(event) => setKind(event.target.value as Node["kind"])}>
                {Object.entries(m.nodeKind).map(([value, label]) => (
                  <option key={value} value={value}>
                    {label}
                  </option>
                ))}
              </select>
            )}
          </Field>
        )}
        <Field label={m.buildings.name} help={m.buildings.nameHelp} error={errors.name}>
          {(field) => <input {...field} name="name" required maxLength={40} defaultValue={node?.name} autoFocus />}
        </Field>
        <Field label={m.buildings.inside} error={errors.parent_id}>
          {(field) => (
            <select {...field} name="parent" defaultValue={node?.parent_id ?? ""}>
              <option value="">{m.buildings.nothing}</option>
              {parents.map(({ node: other }) => (
                <option key={other.id} value={other.id}>
                  {placeOf(nodes, other.id)}
                </option>
              ))}
            </select>
          )}
        </Field>
        <label className="tick">
          <input type="checkbox" name="lift" defaultChecked={node?.has_lift ?? false} />
          {m.buildings.lift}
        </label>
        <div className="actions">
          <Button type="submit" look="main" busy={save.isPending}>
            {node ? m.common.save : m.common.add}
          </Button>
          <Button onClick={close}>{m.common.cancel}</Button>
        </div>
      </form>
    </Dialog>
  );
}

function RemoveDialog({ node, close }: { node: Node; close: () => void }) {
  const api = useApi();
  const society_id = useSocietyId();
  const queries = useQueryClient();
  const remove = useMutation({
    mutationFn: () =>
      result(
        api.POST("/api/v1/societies/{society_id}/structure-nodes/{node_id}/remove", {
          params: { path: { society_id, node_id: node.id } },
        }),
      ),
    onSuccess: async () => {
      await queries.invalidateQueries({ queryKey: [society_id, "structure"] });
      close();
    },
  });
  return (
    <Dialog title={m.buildings.removeAsk(node.name)} close={close}>
      <p>{m.buildings.removeHelp}</p>
      {remove.isError && <Failure error={remove.error} />}
      <div className="actions">
        <Button look="danger" busy={remove.isPending} onClick={() => remove.mutate()}>
          {m.common.remove}
        </Button>
        <Button onClick={close}>{m.common.cancel}</Button>
      </div>
    </Dialog>
  );
}
