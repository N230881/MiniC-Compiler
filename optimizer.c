#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <limits.h>
#include "optimizer.h"
#include "ops.h"

/* Check whether a binary operation can be safely folded */
static int canFoldBinOp(const char *op, int a, int b) {

    if (strcmp(op, "/") == 0 ||
        strcmp(op, "%") == 0) {

        if (b == 0)
            return 0;

        if (a == INT_MIN && b == -1)
            return 0;

        return 1;
    }

    if (strcmp(op, "+") == 0) {
        if (b > 0 && a > INT_MAX - b)
            return 0;

        if (b < 0 && a < INT_MIN - b)
            return 0;

        return 1;
    }

    if (strcmp(op, "-") == 0) {
        if (b > 0 && a < INT_MIN + b)
            return 0;

        if (b < 0 && a > INT_MAX + b)
            return 0;

        return 1;
    }

    if (strcmp(op, "*") == 0) {
        long long result = (long long)a * b;

        return result >= INT_MIN &&
               result <= INT_MAX;
    }

    return strcmp(op, "<") == 0 ||
           strcmp(op, ">") == 0 ||
           strcmp(op, "<=") == 0 ||
           strcmp(op, ">=") == 0 ||
           strcmp(op, "==") == 0 ||
           strcmp(op, "!=") == 0 ||
           strcmp(op, "&&") == 0 ||
           strcmp(op, "||") == 0;
}

/* Check whether a unary operation can be safely folded */
static int canFoldUnOp(const char *op, int a) {

    if (strcmp(op, "-") == 0)
        return a != INT_MIN;

    return strcmp(op, "!") == 0;
}

/* Operations that may produce runtime errors */
static int mayTrap(Instr ins) {

    if (ins.op == OP_BINOP) {
        return strcmp(ins.opstr, "/") == 0 ||
               strcmp(ins.opstr, "%") == 0 ||
               strcmp(ins.opstr, "+") == 0 ||
               strcmp(ins.opstr, "-") == 0 ||
               strcmp(ins.opstr, "*") == 0;
    }

    if (ins.op == OP_UNOP)
        return strcmp(ins.opstr, "-") == 0;

    return 0;
}

/* ---------- Pass 1: Constant Folding ---------- */

static Instr *constantFold(
    Program *p,
    int *outCount,
    int *foldedCount
) {
    int tcount = p->tempCount > 0 ?
                 p->tempCount : 1;

    int *known = calloc(tcount, sizeof(int));
    int *value = calloc(tcount, sizeof(int));

    Instr *out = malloc(
        sizeof(Instr) * (p->count > 0 ? p->count : 1)
    );

    if (!known || !value || !out) {
        fprintf(stderr,
                "Optimizer error: memory allocation failed\n");

        free(known);
        free(value);
        free(out);
        exit(1);
    }

    int n = 0;

    for (int i = 0; i < p->count; i++) {

        Instr in = p->instrs[i];

        if (in.op == OP_LOADCONST) {

            known[in.dst] = 1;
            value[in.dst] = in.ival;

            out[n++] = in;

        } else if (in.op == OP_LOADVAR) {

            known[in.dst] = 0;

            out[n++] = in;

        } else if (
            in.op == OP_BINOP &&
            known[in.src1] &&
            known[in.src2] &&
            canFoldBinOp(
                in.opstr,
                value[in.src1],
                value[in.src2]
            )
        ) {

            Instr ni = {0};

            ni.op = OP_LOADCONST;
            ni.dst = in.dst;

            ni.ival = applyBinOp(
                in.opstr,
                value[in.src1],
                value[in.src2]
            );

            known[in.dst] = 1;
            value[in.dst] = ni.ival;

            out[n++] = ni;

            (*foldedCount)++;

        } else if (
            in.op == OP_UNOP &&
            known[in.src1] &&
            canFoldUnOp(
                in.opstr,
                value[in.src1]
            )
        ) {

            Instr ni = {0};

            ni.op = OP_LOADCONST;
            ni.dst = in.dst;

            ni.ival = applyUnOp(
                in.opstr,
                value[in.src1]
            );

            known[in.dst] = 1;
            value[in.dst] = ni.ival;

            out[n++] = ni;

            (*foldedCount)++;

        } else {

            if (in.op == OP_BINOP ||
                in.op == OP_UNOP) {

                known[in.dst] = 0;
            }

            out[n++] = in;
        }
    }

    free(known);
    free(value);

    *outCount = n;

    return out;
}

/* ---------- Pass 2: Dead Code Elimination ---------- */

static Instr *deadCodeEliminate(
    Instr *in,
    int count,
    int tempCount,
    int *outCount,
    int *eliminatedCount
) {
    Instr *cur = in;
    int curN = count;

    while (1) {

        int *used = calloc(
            tempCount > 0 ? tempCount : 1,
            sizeof(int)
        );

        if (!used) {
            fprintf(stderr,
                    "Optimizer error: memory allocation failed\n");

            free(cur);
            exit(1);
        }

        for (int i = 0; i < curN; i++) {

            Instr ins = cur[i];

            if (ins.op == OP_STOREVAR ||
                ins.op == OP_PRINT ||
                ins.op == OP_IFFALSE_GOTO) {

                used[ins.src1] = 1;
            }

            if (ins.op == OP_BINOP) {

                used[ins.src1] = 1;
                used[ins.src2] = 1;
            }

            if (ins.op == OP_UNOP) {

                used[ins.src1] = 1;
            }
        }

        Instr *next = malloc(
            sizeof(Instr) * (curN > 0 ? curN : 1)
        );

        if (!next) {
            fprintf(stderr,
                    "Optimizer error: memory allocation failed\n");

            free(used);
            free(cur);
            exit(1);
        }

        int nextN = 0;
        int removedThisPass = 0;

        for (int i = 0; i < curN; i++) {

            Instr ins = cur[i];

            int hasResult =
                ins.op == OP_LOADCONST ||
                ins.op == OP_LOADVAR ||
                ins.op == OP_BINOP ||
                ins.op == OP_UNOP;

            if (hasResult &&
                !used[ins.dst] &&
                !mayTrap(ins)) {

                removedThisPass++;

                (*eliminatedCount)++;

                continue;
            }

            next[nextN++] = ins;
        }

        free(used);
        free(cur);

        cur = next;
        curN = nextN;

        if (removedThisPass == 0)
            break;
    }

    *outCount = curN;

    return cur;
}

/* ---------- Main Optimizer ---------- */

OptStats optimizeProgram(Program *p) {

    OptStats stats = {0, 0};

    int foldedCount = 0;
    int n1 = 0;

    Instr *folded = constantFold(
        p,
        &n1,
        &foldedCount
    );

    int eliminatedCount = 0;
    int n2 = 0;

    Instr *final = deadCodeEliminate(
        folded,
        n1,
        p->tempCount,
        &n2,
        &eliminatedCount
    );

    free(p->instrs);

    p->instrs = final;
    p->count = n2;

    stats.foldedCount = foldedCount;
    stats.eliminatedCount = eliminatedCount;

    return stats;
}