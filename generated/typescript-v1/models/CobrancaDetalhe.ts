/* generated using openapi-typescript-codegen -- do not edit */
/* istanbul ignore file */
/* tslint:disable */
/* eslint-disable */
import type { AmbienteEnum } from './AmbienteEnum';
import type { CanalEnum } from './CanalEnum';
import type { Confirmacao } from './Confirmacao';
import type { EstadoEnum } from './EstadoEnum';
/**
 * O que se devolve. Esta forma é um contrato — mudá-la parte clientes.
 */
export type CobrancaDetalhe = {
    /**
     * Referência Up4Pay para getCharge. Guarde-a junto à chave de idempotência.
     */
    readonly referencia: string;
    readonly referencia_do_cliente: string;
    estado: EstadoEnum;
    readonly estado_texto: string;
    canal: CanalEnum;
    readonly canal_texto: string;
    /**
     * Nove dígitos, sem indicativo.
     */
    readonly msisdn: string;
    /**
     * Decimal em texto. Preserve a precisão.
     */
    readonly valor: string;
    readonly moeda: string;
    /**
     * Decimal em texto. Preserve a precisão.
     */
    readonly comissao_valor: string;
    /**
     * Decimal em texto. Preserve a precisão.
     */
    readonly liquido: string;
    readonly descricao: string;
    readonly referencia_do_provedor: string;
    readonly chave: string;
    readonly chave_descricao: string;
    readonly pede_atencao: boolean;
    readonly metadata: any;
    readonly created_at: string;
    readonly confirmado_em: string | null;
    ambiente: AmbienteEnum;
    confirmacao: Confirmacao;
};

